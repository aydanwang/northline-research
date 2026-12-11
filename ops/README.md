# Morning delivery

Four Orca schedules use America/New_York. The 08:20 collection job stores free market observations with actual receipt times and preserves a dated archive. The preparation job wakes before 08:45, freezes the evidence cutoff at 08:45 and prepares a dated report. The delivery job wakes before 09:00 and waits for the clock before sending. The recovery job checks at 09:07 and reuses the same Gmail draft after an uncertain send. The final cutoff is 09:15. These jobs run on the registered Mac and require Orca, network access and an awake host. Each eligible day gets one email to the owner's verified mailbox. If the scan is unavailable, the subject stays consistent and the body identifies the failure.

The checkout's ignored `.local/delivery.json` holds the account selector. Orca maintains Gmail authorization. Local receipts and snapshots are under `.local/mail/YYYY-MM-DD/`. The driver uses separate XNYS and XTSE calendars as the regular US and Canadian market holiday calendars. Market data coverage is documented separately in the scanner.

Create the isolated delivery environment with `python3 -m venv .local/mail-venv` and `.local/mail-venv/bin/pip install -r ops/requirements.txt`. Use `.local/mail-venv/bin/python ops/morning.py calendar` to check eligibility and `.local/mail-venv/bin/python ops/morning.py preview` for a read-only preview. Neither sends mail. The scheduled commands are `prepare --wait`, `deliver --wait`, and `deliver` on recovery. A successful Gmail API response or a recovered matching sent message is required for the delivery receipt.

Run `.local/mail-venv/bin/python -m unittest discover -s tests -p test_delivery.py -v` for the delivery checks. The historical calendar fixture includes Canada Day and the US observance of Independence Day.

The optional `stage` operation creates one private draft before the first send. The delivery job replaces its contents in place and verifies that the connected owner is its sole recipient. Retry state uses the stable Gmail draft ID.
