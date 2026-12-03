# Consent, likeness and AI-labelling: it differs by country

This is a working summary, **not legal advice**. Laws change and differ by country, state and platform. Sources were opened on 2026-12-03: re-read them before a client or paid job, and when the audience is in another country. The safe worldwide default is below the table.

| Where | What it says (short) | Source |
|---|---|---|
| European Union | AI Act Art. 50(4): whoever uses an AI system to make image, audio or video that is a **deepfake** must disclose that it was artificially generated or manipulated. The disclosure must be clear and visible/audible at the first exposure; for evidently artistic, creative, satirical or fictional work it may be made in a way that does not spoil the enjoyment of the work. Applies from 2 Aug 2026. | https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50 |
| China (mainland) | Labelling measures in force since 1 Sep 2025: AI-generated text, images, audio, video and virtual scenes need an **explicit label** people can clearly see (wording with "AI" and "generated"/"synthesised"; placement rules per medium) **and an implicit label in the file metadata**. The standard GB 45438-2025 sets the detail (for video: a label on the opening frame for at least 2 seconds, text at least 5% of the short side). | https://www.gov.cn/zhengce/zhengceku/202503/content_7014286.htm |
| United States - Tennessee | ELVIS Act (Tenn. Code 47-25-1105): unauthorised use of a person's **voice** or likeness is prohibited, with civil action and criminal penalties; also covers tools whose main purpose is to copy an identifiable person's voice. | https://law.justia.com/codes/tennessee/title-47/chapter-25/part-11/section-47-25-1105/ |
| United States - California | Labor Code 927 (AB 2602, from 1 Jan 2025): a contract clause that lets a **digital replica** of someone's voice or likeness replace their work is unenforceable unless the uses are described specifically and the person had a lawyer or union rep. | https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=LAB&sectionNum=927. |
| Everywhere else | Not checked. Many countries have personality, privacy, data-protection or consumer-protection rules; some have new AI rules in progress. Ask a local professional for paid work. | - |

## What the director does by default (everywhere)
1. **Consent gate** for any cloned voice or face: the person's own, or a recorded consent statement saved in the project. The statement template is neutral and can be translated; record it in the speaker's own language. No public figures, ever.
2. **Label AI-generated media by default:** the `AI-generated material` section of `CREDITS.md` (filled by `director_import_asset` and by hand), file metadata with `director_ai_label`, and an **on-screen label** (`visible: start`) for realistic people, synthetic or cloned voices, news-like content, and anything for China, the EU or a platform that asks for it. It costs nothing and satisfies the strictest rule in the table. Say plainly that labelling does not by itself make a video legal.
3. **Never remove a provider's own AI watermark** (some tools forbid it in their terms).
4. **Religious and sacred text** of any faith comes verbatim from the person, with its reference.
5. When the person publishes in a country not in the table, say you have not checked its rules.
