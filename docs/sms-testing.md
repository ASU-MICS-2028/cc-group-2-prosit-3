# Real SMS to test numbers

By default the platform **simulates** SMS: it sends nothing and reports believable delivery counts.
For the demo we can send the approved alert, for real, to a few **team test phones**. Real
subscriber numbers are never stored: the rest of the zone's audience is still simulated, and the
dashboard says so.

## Settings (in `.env` on the server, never in git)

| Setting | Meaning |
|---|---|
| `SMS_PROVIDER` | `simulated` (default), `arkesel` or `sns` |
| `SMS_TEST_NUMBERS` | comma-separated, international form: `+233201234567,+233249876543` |
| `SMS_SENDER_ID` | name shown on the phone (default `AMA-Alert`; Arkesel must approve it) |
| `ARKESEL_API_KEY` | from the Arkesel dashboard (only for `arkesel`) |
| `ARKESEL_SANDBOX` | `true` (default): Arkesel accepts but does not deliver. Set `false` for real delivery |

A bad number (for example `0201234567` without `+233`) stops the API at start-up with a clear message,
so a typo cannot silently send nothing. Logs only ever show masked numbers (`+233…567`).

## Steps: Arkesel (Ghana)

1. Create an Arkesel account at sms.arkesel.com and buy a small bundle (a few cedis is enough).
2. In the dashboard, copy the **API key** (v2) and request the sender ID `AMA-Alert`
   (approval can take a day; until then use the default sender Arkesel gives you).
3. Each teammate who agrees to receive test alerts gives their number. Use only numbers whose owners agreed.
4. On the server, in `~/app/.env` add:

   ```bash
   SMS_PROVIDER=arkesel
   ARKESEL_API_KEY=...            # paste, never commit
   SMS_TEST_NUMBERS=+233...,+233...
   ARKESEL_SANDBOX=true           # first run: no real SMS
   ```

5. Restart: `docker compose up -d api`. Approve a flood alert on the dashboard and check
   `docker compose logs api | grep sms-sent`: it should show `"delivered": 2` (or however many phones).
6. When that works, set `ARKESEL_SANDBOX=false`, restart, approve one more alert, and check the phones.

## Steps: Amazon SNS (on AWS)

1. In the SNS console (eu-west-1), **Text messaging (SMS)** → **Sandbox destination phone numbers** →
   add each test number and enter the code it receives. In the sandbox, SNS only sends to these numbers.
2. Give the server's IAM role permission `sns:Publish` (the managed stack does this; see
   `docs/aws-managed.md`).
3. In `.env`: `SMS_PROVIDER=sns` and `SMS_TEST_NUMBERS=...`, then restart the API.
4. `pip install boto3` is needed in the backend image for this option.

Note: sender IDs are not supported by SNS for every country; Ghanaian networks may show a number instead.

## What the demo shows

The approval record shows the full audience (for example 18,400 Makola subscribers) as the
recipients. Of those, the test phones are real deliveries and the rest are simulated. Say this
plainly in the presentation.
