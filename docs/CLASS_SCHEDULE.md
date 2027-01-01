# Class schedule

Ask **"Hey Jarvis, what are we doing today?"** and Jarvis reads that day from the OCS
class calendar, the same one students see on the OCS site. Nobody has to type a plan in
before class.

## What you can ask

| Question | Answer |
| --- | --- |
| "What are we doing today?" | Everything on the calendar today, class by class. |
| "What is CSA doing tomorrow?" | One course, plus anything that is for everyone. Works for CSA, CSP, CSSE and CSH. |
| "What is on the schedule Friday?" | The coming Friday. |
| "Who is teaching today?" | The same answer. Lesson titles on the calendar carry the presenters' names. |
| "Do we have class Monday?" | The break's name when it is a break day. |

A long day stops after 8 items and Jarvis says how many are left. The daily mission briefing
is separate and still reads `data/mission-briefing.txt`.

## What Jarvis never does

- **Guess.** If OCS can't be reached, or the day is empty, it says that. The question never
  goes to the local AI.
- **Read out personal items.** OCS leaves out every event that belongs to one person, every
  appointment, and all descriptions before it answers.
- **Change the calendar.** The OCS route only reads.

## Setup on the Jarvis computer

Jarvis needs the key that is set as `JARVIS_API_KEY` on the OCS Spring server. Add it to the
private settings file, without quotes:

```bash
mkdir -p ~/.config/jarvis
nano ~/.config/jarvis/jarvis.env      # add a line: JARVIS_API_KEY=<the key>
chmod 600 ~/.config/jarvis/jarvis.env
```

Then let the voice service read that file and restart it:

```bash
systemctl --user edit jarvis-wake.service
# add these two lines, then save:
# [Service]
# EnvironmentFile=-%h/.config/jarvis/jarvis.env
systemctl --user restart jarvis-wake.service
```

## Check it without sound

```bash
set -a; source ~/.config/jarvis/jarvis.env; set +a
~/Jarvis/bin/jarvis-schedule                                # today
~/Jarvis/bin/jarvis-schedule "what is csa doing tomorrow"
```

| Jarvis says | What to fix |
| --- | --- |
| "My OCS key isn't set." | `JARVIS_API_KEY` is missing where Jarvis runs. |
| "OCS didn't accept my key" | The key differs from the server's, or the server has none. |
| "I can't reach the class calendar right now." | The network, or OCS is down. |
