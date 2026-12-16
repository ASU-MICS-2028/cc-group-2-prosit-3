# Community engagement and sustainability plan

**Status:** DRAFT v0.1 for team review. **Owner:** Isaac (community, ethics and documentation).
Answers CLARIFY open question 3 (how citizens sign up and opt out) and the README to-do
"who pays, who maintains, how residents sign up".

A city system only lasts if three things are settled: **who pays**, **who keeps it running**, and
**why residents trust it and stay signed up**. This plan covers the two pilot zones (Makola Market and
East Legon) and how the platform grows after the pilot.

---

## 1. How residents sign up (and leave)

| Channel | How | Who it reaches |
|---|---|---|
| **USSD short code** (e.g. `*xxx#`, through the SMS provider) | Dial, pick zone and language (English, Twi, Ga), confirm | Anyone with any phone, no data needed. **Main channel** |
| **Community sign-up days** | Assembly member, unit committee and market queen mothers register people on a tablet, with spoken consent | Traders, older residents, people who do not read English |
| **Citizen web app** | Report a blocked drain or full bin; optional alert sign-up | Smartphone users |
| **Radio and church/mosque announcements** | Read out the short code before the rainy season | Everyone |

- **Opt out at any time:** reply `STOP` to any alert, or dial the short code and pick "Stop alerts".
  Opt-outs take effect at once.
- **What we keep:** the phone number stays with the SMS provider's contact list, linked to a zone and a
  language. The platform itself stores only the **count** per zone (see [ethics.md](ethics.md)). No names.
- **Consent:** every sign-up says plainly what messages come, how often, and how to stop. This follows
  Ghana's Data Protection Act, 2012 (Act 843); the AMA registers with the Data Protection Commission.

## 2. Keeping people engaged and trusting the alerts

- **Few, useful messages.** Only approved alerts are sent (an officer always approves). "All clear"
  messages close every alert, so people learn the system is careful, not noisy.
- **Local voices.** Alerts in English, Twi and Ga, written with community members
  ([alert-templates.md](alert-templates.md)). Messages name places people know (a lorry station, a market lane).
- **Two-way.** Residents report blocked drains and full bins; they see the report move from "received"
  to "fixed". A closed loop is the strongest reason to stay signed up.
- **Community champions.** One volunteer per market section or neighbourhood: shares alerts by word of
  mouth, helps neighbours sign up, passes on complaints. Recognised by the AMA (certificate, airtime).
- **Feedback after each rainy season.** A short meeting per zone with the assembly member: what worked,
  which alerts were late or wrong. Thresholds are tuned from this (and from the data).
- **Schools and youth.** Simple talks in schools on flood safety and waste; students help parents sign up.

## 3. Who pays

| Cost | Who pays | Notes |
|---|---|---|
| **SMS** | AMA (city budget line for disaster communication); NADMO for flood alerts | About **GHS 1,000 for a rainy-season month** for both pilot zones ([sms-providers.md](sms-providers.md) §4). Plain-text alerts keep it low |
| **Cloud (AWS)** | AMA IT budget | Small at pilot size; check with the AWS Pricing Calculator. RDS and the server are stopped when not needed during development |
| **Sensors and gateways** | Capital grant (see below) for the first batch; AMA budget for replacements | Batteries and damaged units are the main running cost. Costs to confirm with suppliers |
| **Field teams (bins, drains)** | AMA waste and drainage departments | Already paid; the platform makes their routes shorter |

**Funding sources to apply to**

- **Accra Metropolitan Assembly** budget (disaster risk reduction and sanitation lines) and the
  District Assemblies Common Fund.
- **Greater Accra Resilient and Integrated Development (GARID) project** (World Bank-funded flood and
  solid-waste work in the Odaw basin, which includes central Accra).
- **Development partners and foundations** working on urban resilience and climate adaptation.
- **Private partners:** waste companies (better bin routes cut their fuel), telecoms (sponsored SMS or a
  free short code as corporate social responsibility), insurers (fewer flood losses).

**Savings to show**: fewer wasted collection trips (route optimisation), earlier drain clearing before
storms, and lower flood losses for traders. Measure these during the pilot; they are the case for the
AMA to keep paying after the grant ends.

## 4. Who maintains it

| Part | Who | What |
|---|---|---|
| Sensors and gateways | AMA field teams, trained by us | Weekly check from the dashboard (battery, last seen); replace batteries; clean rain gauges and drain sensors after storms |
| Alerts and approvals | AMA and NADMO duty officers | 24/7 rota in the rainy season; escalation if no one approves in time |
| Platform (cloud, code) | AMA IT unit, with a support contract for year one (our team or a local firm) | Updates, backups, alarms by email ([aws-managed.md](aws-managed.md)) |
| Models (flood, bins, air) | AMA IT with a university partner (e.g. Ashesi) | Retrain once a year with the new season's data; compare to the old model before switching (shadow testing is built in) |
| Community champions | Assembly member's office | Recruit, thank, replace |

**Hand-over plan**

1. **Pilot (first rainy season):** our team runs the platform with AMA staff watching and learning.
2. **Shared running (next 6 months):** AMA staff run it; we are on call.
3. **AMA owns it:** documentation, runbooks, and accounts in the AMA's own AWS account. Code stays open source
   so another city or firm can support it.

## 5. Growing beyond the pilot

- Add zones in flood-prone areas next (Kaneshie, Odawna, Alajo along the Odaw), one at a time.
- Each new zone needs: sensors and a gateway, a community sign-up day, champions, and an assembly
  member who agrees to the feedback meetings.
- Share the data with GMet (rainfall), EPA (air quality) and researchers under a data-sharing agreement.

## 6. How we will know it works

| Measure | Target |
|---|---|
| Residents signed up per zone | Grows each month of the pilot |
| Opt-out rate after alerts | Low and stable (a jump means too many or wrong alerts) |
| Time from danger reading to approved alert | Within the approval window |
| Reports from citizens closed | Most within a week |
| Sensor uptime | 99.5% (alarm below that) |
| Champions active | At least one per market section or neighbourhood |

## 7. Risks

| Risk | Plan |
|---|---|
| Funding ends after the grant | Show savings during the pilot; get an AMA budget line before the grant ends |
| Alert fatigue | Few alerts, officer approval, "all clear" messages, feedback meetings |
| Sensor theft or damage | Mount high and out of reach, community champions watch them, spares budget |
| Staff turnover at the AMA | Runbooks, training sessions recorded, more than one trained person per role |
| Low sign-up | USSD and sign-up days, not app-only; work through trusted local leaders |

All figures and partners above need checking before they go into the final report.
