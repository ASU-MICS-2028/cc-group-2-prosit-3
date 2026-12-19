# Diagram sources

The diagrams in `docs/diagrams` are drawn from these scripts in the style of AWS reference architectures, using the official AWS Architecture Icons (from the `aws-icons` npm package).

```bash
npm pack aws-icons && mkdir -p /tmp/icons/npm && tar xzf aws-icons-*.tgz -C /tmp/icons/npm
python3 arch.py        # writes arch.svg and arch.png (needs rsvg-convert)
FS=1.25 OUTSUF=_slide python3 workflow.py   # larger text for slides
```

`awsd.py` holds the shared parts: AWS group boxes (cloud, region, VPC, subnets, security groups), icons with labels, arrows and numbered step badges.

`slided.py` draws in the slide deck's style instead (Montserrat, grey cards, dark panels, round icons from Lucide). `tree2.py` (problem tree), `asis2.py` (as-is workflows), `flow_df.py` (data flow) and `flow2.py` (alert workflow) use it.
