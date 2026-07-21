"""
Campaign Engine – orchestrates multi-device SMS sending with retry logic.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from queue import Queue, Empty
from threading import Thread, Event, Lock
from typing import Callable

from core.device_manager import DeviceManager, DeviceWorker
from core.serial_manager import ATError
from database import db_manager as db

logger = logging.getLogger(__name__)

MAX_REASSIGNMENTS = 10
NO_DEVICE_TIMEOUT = 120  # seconds to wait for a device before giving up


@dataclass
class CampaignProgress:
    campaign_id: int
    total: int
    sent: int
    failed: int
    pending: int
    messages_per_minute: float
    estimated_seconds: float
    status: str  # running / paused / completed / failed / cancelled

    @property
    def percent(self) -> float:
        if self.total == 0:
            return 0.0
        return (self.sent + self.failed) / self.total * 100


ProgressCallback = Callable[[CampaignProgress], None]


class CampaignEngine:
    """
    Sends a campaign by distributing recipients across available GSM devices.
    Each device pulls jobs from a shared queue in its own thread, so sending
    happens truly in parallel. If a device disconnects, its unfinished job is
    put back on the queue so another device can pick it up.

    A campaign can be paused or cancelled mid-flight, and resumed later —
    resuming simply re-runs the campaign, which only ever picks up recipients
    still in 'pending' or 'retry' status, so nothing is re-sent or lost.
    """

    def __init__(self, device_manager: DeviceManager,
                 on_progress: ProgressCallback | None = None) -> None:
        self._dm = device_manager
        self._on_progress = on_progress
        self._stop_events: dict[int, Event] = {}
        self._stop_reason: dict[int, str] = {}  # campaign_id -> "paused" | "cancelled"
        self._active: dict[int, Thread] = {}

    # ── Public API ────────────────────────────────────────────────────────────

    def start_campaign(self, campaign_id: int, device_ports: list[str] | None = None) -> None:
        """Start (or resume) a campaign. Only recipients still pending/retry
        are sent — already-sent or permanently-failed ones are left alone."""
        if campaign_id in self._active:
            logger.warning("Campaign %d already running", campaign_id)
            return
        self._stop_reason.pop(campaign_id, None)
        stop_event = Event()
        self._stop_events[campaign_id] = stop_event
        t = Thread(target=self._run_campaign, args=(campaign_id, device_ports, stop_event),
                   name=f"campaign-{campaign_id}", daemon=True)
        self._active[campaign_id] = t
        t.start()

    def resume_campaign(self, campaign_id: int, device_ports: list[str] | None = None) -> None:
        """Alias for start_campaign — resuming a paused/cancelled/failed
        campaign is exactly the same operation as starting it."""
        self.start_campaign(campaign_id, device_ports=device_ports)

    def pause_campaign(self, campaign_id: int) -> None:
        """Stop sending, but mark the campaign so it can be resumed later."""
        self._stop_reason[campaign_id] = "paused"
        stop_event = self._stop_events.get(campaign_id)
        if stop_event:
            stop_event.set()
        else:
            db.update_campaign_status(campaign_id, "paused")

    def stop_campaign(self, campaign_id: int) -> None:
        """Cancel the campaign. Recipients not yet sent stay 'pending' and
        can still be picked up later via resume_campaign if desired."""
        self._stop_reason[campaign_id] = "cancelled"
        stop_event = self._stop_events.get(campaign_id)
        if stop_event:
            stop_event.set()
        else:
            db.update_campaign_status(campaign_id, "cancelled")

    def is_running(self, campaign_id: int) -> bool:
        t = self._active.get(campaign_id)
        return t is not None and t.is_alive()

    # ── Orchestrator ──────────────────────────────────────────────────────────

    def _run_campaign(self, campaign_id: int, device_ports: list[str] | None,
                       stop_event: Event) -> None:
        campaign = db.get_campaign(campaign_id)
        if not campaign:
            logger.error("Campaign %d not found", campaign_id)
            return

        db.update_campaign_status(campaign_id, "running")

        recipients = db.get_pending_recipients(campaign_id)
        total = campaign["total"]
        delay = campaign["delay_seconds"]
        max_retries = campaign["retry_count"]

        job_queue: Queue[dict] = Queue()
        for r in recipients:
            job_queue.put(dict(r))

        start_time = time.time()
        running_ports: set[str] = set()
        running_lock = Lock()
        threads: list[Thread] = []

        def emit() -> None:
            # Counts are always re-derived from the DB (source of truth), so
            # a pause/resume or a crash mid-send can never desync the numbers
            # shown to the user from what actually happened to each recipient.
            sent, failed = db.get_campaign_counts(campaign_id)
            elapsed = time.time() - start_time
            done = sent + failed
            mpm = (done / elapsed * 60) if elapsed > 0 else 0
            remaining = total - done
            eta = (remaining / (done / elapsed)) if done > 0 and elapsed > 0 else 0
            db.update_campaign_status(campaign_id, "running", sent=sent, failed=failed)
            if self._on_progress:
                prog = CampaignProgress(
                    campaign_id=campaign_id, total=total, sent=sent, failed=failed,
                    pending=job_queue.qsize(),
                    messages_per_minute=round(mpm, 1),
                    estimated_seconds=round(eta),
                    status="running",
                )
                try:
                    self._on_progress(prog)
                except Exception:
                    pass

        def device_loop(device: DeviceWorker) -> None:
            with running_lock:
                running_ports.add(device.info.port)
            try:
                while not stop_event.is_set():
                    if device.info.status in ("disconnected", "error"):
                        logger.info("Device %s unavailable, stopping its campaign thread",
                                    device.info.port)
                        break
                    try:
                        job = job_queue.get_nowait()
                    except Empty:
                        break

                    needs_reassign = self._process_job(
                        device, job, max_retries, delay, stop_event
                    )

                    if needs_reassign:
                        reassigns = job.get("_reassigns", 0) + 1
                        if reassigns <= MAX_REASSIGNMENTS:
                            job["_reassigns"] = reassigns
                            job_queue.put(job)
                            db.insert_log(
                                "WARNING",
                                f"Message vers {job['phone']} réaffecté (perte de {device.info.port})",
                                module="campaign", device_port=device.info.port,
                            )
                        else:
                            db.update_recipient_status(
                                job["id"], "failed", device_port=device.info.port,
                                error="Nombre maximal de réaffectations dépassé",
                            )
                    emit()
            finally:
                with running_lock:
                    running_ports.discard(device.info.port)

        def spawn_for(devices: list[DeviceWorker]) -> list[Thread]:
            spawned = []
            for d in devices:
                with running_lock:
                    if d.info.port in running_ports:
                        continue
                t = Thread(target=device_loop, args=(d,),
                           name=f"campaign-{campaign_id}-{d.info.port}", daemon=True)
                spawned.append(t)
                t.start()
            return spawned

        if device_ports:
            initial_devices = [self._dm.get_worker(p) for p in device_ports]
        else:
            initial_devices = self._dm.get_ready_devices()
        initial_devices = [d for d in initial_devices if d is not None and d.is_ready]
        threads.extend(spawn_for(initial_devices))

        # Supervise: keep feeding ready devices into the pool, including ones
        # that reconnect mid-campaign, until the queue drains or we time out.
        idle_cycles = 0
        while not job_queue.empty() and not stop_event.is_set():
            threads = [t for t in threads if t.is_alive()]
            if not threads:
                candidates = self._dm.get_ready_devices()
                new_threads = spawn_for(candidates)
                if new_threads:
                    threads.extend(new_threads)
                    idle_cycles = 0
                else:
                    idle_cycles += 1
                    if idle_cycles * 5 > NO_DEVICE_TIMEOUT:
                        logger.warning("Campaign %d: no device available, giving up", campaign_id)
                        break
                    stop_event.wait(timeout=5)
            else:
                stop_event.wait(timeout=1)

        for t in threads:
            t.join(timeout=30)

        sent, failed = db.get_campaign_counts(campaign_id)
        if stop_event.is_set():
            final_status = self._stop_reason.get(campaign_id, "cancelled")
        elif not job_queue.empty():
            final_status = "failed"
        else:
            final_status = "completed"

        db.update_campaign_status(campaign_id, final_status, sent=sent, failed=failed)

        if self._on_progress:
            prog = CampaignProgress(
                campaign_id=campaign_id, total=total, sent=sent, failed=failed,
                pending=job_queue.qsize(), messages_per_minute=0, estimated_seconds=0,
                status=final_status,
            )
            try:
                self._on_progress(prog)
            except Exception:
                pass

        self._active.pop(campaign_id, None)
        self._stop_events.pop(campaign_id, None)
        self._stop_reason.pop(campaign_id, None)
        logger.info("Campaign %d finished: sent=%d failed=%d status=%s",
                    campaign_id, sent, failed, final_status)

    # ── SMS Sending with retry ─────────────────────────────────────────────────

    def _process_job(self, device: DeviceWorker, job: dict,
                      max_retries: int, delay: float,
                      stop_event: Event) -> bool:
        """
        Send one job on `device`. Returns True if the job needs to be
        reassigned to another device (this one died mid-send). Every terminal
        outcome (sent / permanently failed) is written straight to the DB, so
        the recipient's status is always the single source of truth — the
        engine never needs to "remember" counts across a pause/resume.

        If the campaign is being paused or cancelled mid-attempt, the
        recipient is left exactly as it was (pending/retry) so the next
        resume picks it up again — nothing is sent twice or silently dropped.
        """
        recipient_id = job["id"]
        phone = job["phone"]
        message = job["message"]

        for attempt in range(max_retries):
            if stop_event.is_set():
                return False
            if device.info.status in ("disconnected", "error"):
                return True

            try:
                device.send_sms(phone, message)
                db.update_recipient_status(recipient_id, "sent", device_port=device.info.port)
                db.insert_log("INFO", f"SMS envoyé à {phone}", module="campaign",
                              device_port=device.info.port)
                time.sleep(delay)
                return False
            except ATError as exc:
                # Modem-level error (e.g. CMS/CME ERROR) — retry on the same device.
                logger.warning("Attempt %d/%d (modem) for %s: %s",
                                attempt + 1, max_retries, phone, exc)
                if attempt < max_retries - 1:
                    db.update_recipient_status(recipient_id, "retry", error=str(exc))
                    time.sleep(delay * 2)
                else:
                    db.update_recipient_status(recipient_id, "failed",
                                                device_port=device.info.port, error=str(exc))
                    db.insert_log("ERROR", f"Échec SMS vers {phone}: {exc}",
                                  module="campaign", device_port=device.info.port)
                    return False
            except Exception as exc:
                # Timeout, port disconnected, or any other connection loss —
                # don't burn retries on a dead device, hand it to another one.
                logger.warning("Connection error on %s sending to %s: %s",
                                device.info.port, phone, exc)
                db.update_recipient_status(recipient_id, "retry", error=str(exc))
                db.insert_log("ERROR", f"Erreur de connexion sur {device.info.port}: {exc}",
                              module="campaign", device_port=device.info.port)
                return True

        return False
