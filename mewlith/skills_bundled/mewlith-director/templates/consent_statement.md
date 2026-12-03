# Voice consent statement (record this, read it aloud, keep the recording in `consent/`)

The speaker reads this in their own voice, clearly, once (about 15 seconds). Replace the <...> parts first. **Translate it into the speaker's own language if that is easier for them**, and record it in that language; keep the transcript in both.

> "My name is <FULL NAME>. Today is <DATE>. I give <WHO WILL USE THE VOICE, e.g. my company / the video's producer> permission to create and use an AI copy of my voice for <PURPOSE, e.g. the promo videos for my shop>. I understand it will be labelled as an AI-generated voice, and that I can withdraw this permission at any time."

Checklist before registering with `consent_gate.py`:
- [ ] The person on the recording is the person named (the assistant cannot verify this - the user confirms it).
- [ ] The recording is a *separate file* from the reference voice sample.
- [ ] Scope and (optional) expiry date are written down in `--scope` / `--expires`.
- [ ] The speaker has heard what will be said in their voice (for anyone other than the user).
- [ ] Transcript saved (`--statement-text`).

Never accept: a statement recorded by someone else, text-only "consent", consent "on behalf of" another person, or a public figure's voice taken from media.
