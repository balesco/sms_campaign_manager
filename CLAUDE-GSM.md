# CLAUDE.md

# SMS Campaign Manager – Functional & Technical Specification

## Purpose

Develop a desktop application in **Python** that sends SMS campaigns using one or more GSM phones connected via USB (COM ports). The software communicates directly with the phones using **AT commands** and does not require an online SMS gateway.

---

# Goals

The application must:

- Detect GSM phones connected on COM ports.
- Send individual SMS and SMS campaigns.
- Support multiple phones simultaneously.
- Import recipients from **XLSX** and **CSV** files.
- Personalize each message using variables from imported columns.
- Queue messages and retry failures.
- Display live progress.
- Log all communications.

---

# Technology

- Python 3.12+
- PySide6
- pySerial
- SQLite
- pandas
- openpyxl

---

# Main Modules

- Device Manager
- Serial Manager
- Contact Manager
- Campaign Manager
- Template Engine
- Scheduler
- Logger
- Settings

---

# GSM Device Management

The software shall automatically scan available COM ports.

For each port:

1. Open serial connection.
2. Send `AT`
3. Wait for `OK`
4. Retrieve information (`ATI`, `AT+CGMI`, `AT+CGMM`, `AT+CGSN`, `AT+CNUM`)
5. Display:
   - COM Port
   - Manufacturer
   - Model
   - IMEI
   - Phone number
   - Status
   - Signal strength

Each phone works independently in its own worker thread.

---

# Contacts

Recipients can be:

- Added manually
- Imported from CSV
- Imported from XLSX

The first row is considered the header.

Example:

| Name | Phone | Formation | Date | City |
|------|------|-----------|------|------|
| Ahmed | +23566000000 | Python | 15/07 | N'Djamena |

---

# Column Mapping

After importing, the application displays a mapping interface.

The user maps:

- Phone Number → mandatory

All other columns become dynamic variables.

---

# Message Templates

The editor supports placeholders.

Example:

Bonjour %name%,

Merci de vous être inscrit à la formation %formation%.

Votre session aura lieu le %date%.

Variables are generated automatically from imported columns.

Supported syntax:

- %name%
- %formation%
- %date%
- %city%

Variables are case-insensitive.

---

# Variable Browser

The editor displays all available variables.

Double-click inserts the variable.

A preview panel shows the generated SMS for the selected recipient.

---

# Validation

Before sending:

- Unknown variables are highlighted.
- Missing phone numbers are reported.
- Duplicate numbers can be removed.
- Invalid numbers block campaign execution.

---

# Campaign Workflow

1. Import recipients
2. Map columns
3. Write message template
4. Validate
5. Select GSM devices
6. Configure delay
7. Start campaign

---

# Sending Engine

For every recipient:

- Replace variables.
- Select an available device.
- Send SMS using:
  - AT+CMGF=1
  - AT+CMGS
- Wait for confirmation.
- Update database.
- Continue.

---

# Multi-device Scheduler

If several phones are connected, distribute messages automatically.

Each device has its own queue and thread.

If a phone disconnects, reassign pending messages.

---

# Retry

Retry on:

- Timeout
- CMS ERROR
- CME ERROR
- Port disconnected

Retry count configurable.

---

# Dashboard

Display:

- Connected phones
- Active campaigns
- Pending messages
- Sent messages
- Failed messages
- Messages/minute
- Estimated remaining time

---

# Logs

Display AT command history.

Example:

```
>> AT
<< OK

>> AT+CMGF=1
<< OK

>> AT+CMGS="+23566000000"
<< >

>> Bonjour Ahmed

<< +CMGS: 42
<< OK
```

---

# Database

Tables:

- devices
- contacts
- campaigns
- campaign_recipients
- logs

---

# UI

Pages:

- Dashboard
- Devices
- Contacts
- Campaigns
- Logs
- Settings

---

# Future Improvements

- Unicode SMS
- Multipart SMS
- Delivery reports
- Scheduled campaigns
- Inbox reader
- REST API
- Web interface
- Multi-user support

---

# Coding Standards

- Modular architecture
- Type hints
- MVC/MVVM separation
- Extensive logging
- Unit-testable code
- Responsive UI

---

# Objective for Claude

Generate a production-ready Python application that follows this specification exactly, using clean architecture, PySide6 for the interface, SQLite for persistence, pySerial for GSM communication, and a scalable design that supports future features without major refactoring.
