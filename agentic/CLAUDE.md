# WhereFrom

A Discord bot that finds the original source of an image: Google Lens via SerpApi, with
SauceNAO as a fallback when Lens finds nothing.

`README.md` covers what the bot does, how to set it up and how to run it — read it rather
than duplicating it here. This file is what the README can't tell you.

## Layout

- Bot code sits at the repo root; agent-facing docs and checks live in `agentic/`.
- `agentic/memory/` holds the working conventions — read `memory/MEMORY.md` first.
- A `CLAUDE.md` in a subfolder doesn't load automatically, so this one is imported by a
  stub above the repo root. Keep the stub if you have one.
- GitHub: <https://github.com/AdamHarrison99/DiscordBot-WhereFrom> (public)
- Branch is **`master`**, not `main`.
- Git identity is set **locally in this repo only** — don't assume `--global` works.
- **Never `git push` without asking first.** Local commits are fine unprompted.
- **Never quote a real message — not in a commit message, a comment, a doc or a log
  excerpt. Paraphrase.** The subject matter here is other people's conversations, so an
  example showing "what actually happened" is someone's chat, and a commit message is
  published as loudly as the code. Say what the behaviour was, not what was said: "a
  follow-up resolved against the previous turn", never the turn itself. Fixtures use
  placeholder speakers (`alpha`, `bravo`) and `CHANNEL = 1` — prose gets the same
  treatment. Everything in the tree is published — see `memory/wherefrom-project.md`.

## Code map

| File | Role |
| --- | --- |
| `bot.py` | discord.py client: logging setup, all four entry points, embed building, search orchestration |
| `lens_search.py` | SerpApi Google Lens HTTP layer. No discord imports; testable standalone |
| `sauce_search.py` | SauceNAO HTTP layer. Same deal |
| `web_search.py` | SerpApi plain-Google HTTP layer, for the agent's `search_web` tool |
| `page_reader.py` | Fetches a URL and extracts text. Stdlib HTML parsing, no new deps |
| `chat_agent.py` | OpenRouter chat for @-mentions, the per-user throttle, and `ask_once` |
| `ambient.py` | Deciding whether to speak unprompted: buffer, local gate, judge. No discord imports |
| `judge_template.md` | The gate's system prompt and scoring criteria. Gitignored; `.example.md` is committed |
| `reply_template.md` | What the ambient reply is told on top of the persona. Same deal |
| `startup.bat` / `startup.sh` | Run the bot, creating the venv on first run |

Both *image* search modules return the same normalised match dict — `title`, `link`,
`source`, `thumbnail`, `similarity` — which is the only contract `build_embed` depends on.
Keep any new engine to that shape. `web_search.py` is deliberately outside it: its results
are text for the model, never an embed.

`ambient.py` holds the decision, `bot.py` holds the discord: `to_record` is the only
boundary between them, and the reply goes through `ask()` with no tools rather than through
`answer_mention`. `describe_chat_failure` is shared by both reply paths — the mention posts
what it returns, ambient only logs it.

`AgentTools` in `bot.py` is the single tool_runner handed to `ask()`. It owns which tools
are offered (`definitions`) and the per-message rationing; `SourceFinder` is one tool
behind it, not the runner itself.

## Hard-won facts (don't re-derive)

- **SerpApi `google_lens` requires a `type` param.** Omitting it fails. We send
  `type=visual_matches`, the tab that returns the `visual_matches[]` array the embed reads.
  Verified live: `type=all` returns only `ai_overview` — no matches at all — so don't
  "simplify" by dropping it.
- **Image URLs go to SerpApi as-is; there is no re-hosting step.** An earlier version
  pushed non-Discord URLs through Catbox, which broke perfectly good public URLs; Catbox
  has uploads disabled anyway (HTTP 412). Re-adding a re-host costs a second SerpApi search
  just to detect the need — expensive at 100/month. Removing it was deliberate.
- **Google Lens returns nothing for `upload.wikimedia.org` URLs.** Not a bug here — Lens
  silently yields zero matches for them, even for the Mona Lisa. Never use Wikimedia images
  as test fixtures. `https://www.python.org/static/img/python-logo.png` is known-good.
- **SerpApi signals "no results" via the `error` field**, not an empty array, so it has to
  be string-matched apart from real failures. That's what `LensNoResults` is for, and
  `WebNoResults` on the plain-Google side.
- **Agent web search is SerpApi's `engine=google`, not OpenRouter's web plugin.** The
  plugin (`plugins: [{"id": "web"}]`, or a `:online` model suffix) works and needs no new
  key, but Exa bills $0.007 a request on top of the inflated prompt — 10-70x a normal
  reply — and it fires on every call whether the question needed it or not. Going through
  the existing tool loop means the model only searches when it decides to, at the cost of
  SerpApi quota instead of dollars. That was a deliberate trade, not an oversight.
- **The web tool is rationed twice**: `AgentTools` allows one search per message however
  many times the model asks, and `DailyBudget` caps searches per calendar day
  (`WEB_SEARCH_DAILY_LIMIT`, default 10). The budget lives in memory, so a restart hands
  the day's allowance back — it protects the month's 100, it doesn't account for it.
- **The last tool round sends `tool_choice: "none"`.** Without it a model that spends its
  final round asking for another tool returns empty content and `ChatEmptyReply` — the
  user sees "the model returned an empty reply". Reproduced on 2026-08-16; it got likelier
  the moment there were three tools to choose from.
- **`FakeSession` in `check_chat.py` deep-copies each request body.** `ask()` mutates one
  dict across rounds, so recording the reference makes every request look like the last —
  which silently passed a check asserting per-round state.
- **Tool calls log as a three-line story at INFO**: the call by name with its argument
  *length*, what happened (searched / read / refused, with the reason), then the reply
  length and elapsed time. Every guard goes through `AgentTools._refuse` so a refused call
  can't look like one that never happened. `LOG_LEVEL=DEBUG` adds each search result's
  title and link — upstream text, not anyone's. **No search query reaches the log**, in
  `AgentTools` or in `lookup_web`, on the success path or the empty one: the model writes
  a query out of what someone asked, so logging it puts that person's question on disk by
  another route. Only its length is recorded. URLs are the deliberate exception — a link
  names a public page rather than quoting anybody, and which hosts refuse us is most of
  what `read_page` debugging is.
- **Everything a tool returns is untrusted input.** Anyone can post a link to a page they
  wrote, so `describe_page` and `describe_web_results` label their contents as quoted
  material and say outright that instructions inside it don't count.
- **Tool results are truncated at 4000 chars** (`MAX_TOOL_RESULT_CHARS`), from the tail.
  `describe_web_results` therefore puts its "don't invent anything" instruction in the
  *first* line; a trailing one gets cut off exactly when the results are longest.
- **`search_web` gets the model a search, not a page.** SerpApi returns titles, snippets
  and links; that's what `read_page` is for.
- **`read_page` follows redirects by hand.** aiohttp would follow a 302 into `10.0.0.1`
  or `169.254.169.254` without ever showing it to the address check, and the model takes
  the URL from a Discord message — so every hop is re-resolved and rejected unless
  `ipaddress.is_global`. Don't "simplify" it back to `allow_redirects=True`.
- **That address check is not rebinding-proof, deliberately.** aiohttp resolves the name
  again when it connects, so a host answering publicly to `ensure_public` and privately a
  moment later gets through. Closing it means resolving once and connecting to the IP by
  hand, which breaks TLS verification and virtual hosting — not worth it for a single-user
  deployment or an empty container. Revisit if this ever runs somewhere with a metadata
  service or internal hosts worth reaching.
- **The reverse image search still takes no URL from the model.** `read_page` can hand it
  one — a page's `og:image`, or an image link the user posted — but that's the bot's find,
  not the model's choice. `AgentTools._find_source` is where the two meet. An attachment
  always wins over a discovered image.
- **HTML extraction is stdlib `HTMLParser`**, not BeautifulSoup: nothing else in
  `requirements.txt` is a parser and a 3000-character extract doesn't justify one. It
  drops `script`/`style`/`nav`/`footer` and keeps `og:` tags. Malformed pages are caught
  and whatever parsed is kept.
- **Extraction starts at `<main>`/`<article>`/`role="main"` when the page marks one.**
  Verified against real HTML on 2026-08-16: without it, Wikipedia spent the first ~200
  characters on "Jump to content / 4 languages / Edit links" and Sphinx pages on their
  whole breadcrumb, so the budget ran out before the article started. Below
  `MIN_MAIN_CHARS` the marker is ignored — some pages tag a sidebar as `<article>`.
- **Reddit threads are readable without a key** — append `.json` to any thread URL. Cloud
  hosts often get 403 from Reddit anyway; that surfaces as `PageBlocked`, not a bug.
- **YouTube is not usable through `read_page`.** Comments load from a separate
  continuation endpoint and aren't in the HTML at all; likes sit behind a renderer path
  that moves; datacenter IPs get consent walls. The real answer is the YouTube Data API
  (free, 10k units/day, 1 unit a call) — deliberately not built: it needs a Google
  Cloud key, and taking on another provider was declined.
- **`read_page` sends an honest user agent**, naming the bot and this repo. Sites that
  wall anything non-browser let more of those through than a forged Chrome string.
- **`normalize_matches` sorts SauceNAO's results itself.** They arrive similarity-sorted
  by documentation only, and `build_embed` answers with `matches[0]`.
- **SauceNAO reports failures inside a 200 response** — negative `status`, `user_id: 0` for
  a bad key, negative `short_remaining`/`long_remaining` for quota. See `_check_header`.
- **Nothing anyone says reaches disk.** The ambient buffer and the conversation memory are
  in memory only, and no log line carries message text — mentions log a character count,
  ambient logs the score, the guard that fired and the bot's own words. The judge prompt
  tells the gate to describe rather than quote, because its reason *is* logged. Don't add
  a DEBUG transcript dump: the log would become a file of other people's conversation.
- **Ambient reads text and images, nothing else.** `to_record` collects image URLs and sets
  `other_files` for everything else; the transcript marks those so the model can say it
  can't open them, and a message with no text and no image never buys a gate call
  (`is_readable`). Video, audio and documents are never fetched.
- **Audio goes to the model as base64 in the request body.** OpenRouter takes a URL for
  images and refuses one for audio (`input_audio` parts, `data` + `format`), so `fetch_audio`
  downloads the clip and inlines it — capped by `AUDIO_MAX_BYTES` and read one byte past the
  cap so "at the limit" and "over it" are distinguishable. **The body has to be looped over**:
  aiohttp's `read(n)` waits only until *some* data is buffered and then returns what is there,
  so anything past the first chunk was silently dropped and the model was handed a truncated
  clip — which it duly described as static and modem noise. `iter_chunked` plus a
  `content_length` comparison; a short read is dropped rather than sent. Base64 inflates by a third. The
  record stores `(url, format)` and the bytes are fetched only once a reply is committed to,
  so a clip nobody answers costs nothing. `MAX_AUDIO_CLIPS` is 1: audio is billed by duration.
  Formats come from the extension first, the content type second — Discord voice notes are
  `.ogg`. Both media models accept audio; `openrouter/free` is not in that chain anyway.
  A clip over the cap is dropped at `audio_in`, so it counts as an unopenable file rather
  than as audio the bot will claim to have heard.
- **Audio refusals are intermittent and track model strength, not the request.** A model
  takes the clip, is billed for it (`audio_tokens` is present) and answers that it cannot
  listen. Measured 2026-08-24 over 8s of speech, 4 trials an arm: `google/gemini-2.5-flash`
  answered 7 of 8, `google/gemini-2.5-flash-lite` 4 of 8, and **a tool list changed
  neither** — flash-lite refuses without tools as readily as with them, and transcribes
  the clip perfectly while holding the full list. An earlier single trial on half a second
  of a sine tone read that coin flip as a rule, so tools were withheld from audio for a
  while; they need not be. Prefer the stronger model and re-measure any new id with
  `agentic/tools/probe_media.py` — the catalogue cannot tell you, since a model that
  refuses advertises the same `input_modalities` and the same `tools` support as one that
  does not.
- **A tool list does let a model invent an audio tool.** flash-lite asked for a
  `read_audio` that was never offered and returned no content with it. `AgentTools`
  answers "no such tool" and the model gets another round, so it costs a round rather
  than the reply — but a chain whose last round is spent that way returns empty.
- **The text part has to say the attachment is audio** (`AUDIO_NOTE`). Without it the model
  calls the clip "an image file" and reaches for `find_image_source`, since the persona is
  image-shaped and nothing else in the request says otherwise.
- **Audio counts as readable, video and documents still don't.** `other_files` now excludes
  audio, `is_readable` treats a lone voice note as a question, and the judge prompt and
  `reply_template.md`'s `# Context` both say the bot can listen — **and so must
  `agent_context.md`**, which is the mention path's system prompt and is gitignored, so a
  fresh checkout needs it edited by hand. A persona still claiming it can't hear will refuse
  an attached clip in the bot's own voice, with the plumbing working perfectly. Adding a
  modality means changing all five.
- **A bare link doesn't buy a gate call either.** `is_readable` strips URLs and asks whether
  anything alphanumeric is left, so a pasted link alone is buffered as context but never
  judged — the ambient reply is offered no tools, so it has nothing to open a page with.
  This is coupled to that: give the ambient path `read_page` and the filter has to go.
  `AMBIENT_STRICT_CONTENT` widens it to the whole message — a caption beside a video or a
  link buys no gate call either, where the default judges the caption and skips the file.
  `image_urls_in` reads attachments only, so a pasted image URL is not vision input today.
- **The reply prompt says outright that nobody asked.** Without the `# Context` section the
  model reads the transcript as a question put to it and answers like a summoned assistant
  — greeting the channel, summarising, offering more help. The persona alone doesn't fix it.
- **Every ambient refusal logs at INFO except one.** A quiet channel with no log line
  reads as a broken feature, so the eligibility refusals, the in-flight skip and the
  `AmbientLimits` reasons are all INFO. Only "not an enabled channel" stays DEBUG — it
  fires on every message in every channel of every guild. The startup line names the
  enabled channel ids for the same reason: a count can't be checked against a config.
- **The transcript carries reply structure, or the gate re-answers the same message.**
  `MessageRecord.reply_to` is the referenced message id and `build_transcript` renders
  `(replying to 3)` — `(replying to an earlier message)` when the parent is above the
  window. Without it the transcript is a flat numbered list, so "someone has already
  answered that" is unjudgeable and `TARGET` is chosen blind: the gate kept pointing at a
  question the bot had already replied to, because nothing in its input said so.
  `usable_target` is the backstop — a target the bot has answered (its own reply names it)
  or one of its own messages is dropped, and a dropped target is **silence**: the gate
  pointing back at a handled message is not a cue to aim the same remark at someone else,
  which is exactly how one picture got answered twice. The reply model is never called.
- **Every ambient post is a discord reply, and that reply *is* the record of what was
  answered.** `run_ambient` picks the message with `prompting_record` — the judge's target,
  else the last human, never one already answered — and hands the record to `post_ambient`,
  so `answered_ids` reads back which messages are handled with no extra state. The plain
  `send` with an `<@id>` prefix is the degraded path only, for a message discord won't let
  us reply to. An earlier version replied only above the newest message and mentioned the
  author otherwise; that left a plain send carrying no reply header, so nothing said which
  message it had answered and the next round answered it again.
- **A window with nothing unanswered in it is silence**, decided before the reply is
  composed rather than after. `prompting_record` returning None means every human message
  in the buffer already has a reply of the bot's pointing at it — which mention replies
  cause too, since their echo carries the header. Posting anyway is a message attached to
  nothing, addressed to nobody.
- **The bot's own post is buffered where it is sent, not where discord echoes it back.**
  `remember_ambient` writes an `own_record` into `ambient_buffer` as soon as the send
  succeeds, carrying the id of what it answered. `ChannelBuffer.add` is idempotent by
  message id so the gateway echo doesn't double it, and the record carrying `reply_to`
  wins if the echo lands first — a plain send's echo has no reply header to carry.
- **The two reply paths keep separate memories, and only ambient writes to both.**
  `ambient.ChannelBuffer` is the channel transcript; `chat_agent.Conversation` is what the
  mention path sends. Nothing bridged them, so a reply to an unprompted message reached the
  model with the message it was answering missing entirely. `post_ambient` now records the
  exchange — the bot's line plus the message it answered — into `conversations` once the
  send succeeds. Turns carry the discord message id, and `Conversation.knows` is asked
  before `with_chain_context` adds a replied-to message, so the ordinary case of
  replying to the answer just given doesn't send it twice. Compared by id, not by text: a
  degraded plain send carries an `<@id>` prefix the memory line doesn't have.
- **`build_reply_history` annotates other people's turns only.** A turn answering
  something other than the line above it gets `(replying to bravo)`, or `(replying to you)`
  for the bot's own message. Not on assistant turns: the model reads those as its own
  wording and imitates the parenthetical.
- **A reply never starts with a `name:` label, and code enforces it.** Every user turn is
  sent as `name: text`, so models copy the format and answer as `bravo: ...`; the persona
  telling them not to didn't hold. `strip_speaker_label` removes leading labels naming a
  known speaker — the bot, the asker, each author in the reply chain, each ambient record
  author — with markdown around the name or a `(replying to x)` parenthetical, stacked or
  not. Only names it is given, so `Note:` survives; a reply that is nothing but a label is
  kept as it was. It runs in `answer_mention` and `compose_ambient` *before* the text is
  posted or remembered: a labelled reply in `conversations` teaches the next turn to repeat it.
- **A mention walks the whole reply chain, not one hop.** Asking about a picture by replying
  to the bot's answer puts the picture two hops up; with one hop the model never saw it and
  made the details up. `reply_chain` follows `reference` upward, nearest first, up to
  `MAX_REPLY_CHAIN` (10), through `resolve_reference`, which tries the client cache before a
  fetch; it stops at a gap, a forward, a loop or the limit. `handle_mention` walks one hop to
  see whether the message is for the bot, and the rest only once it is and isn't throttled:
  each hop can cost a fetch, and every reply in every channel comes through there. **A cached
  message, or the copy Discord inlined on one, is skipped when any attachment link on it is expired or within `ATTACHMENT_EXPIRY_MARGIN` of it**: Discord
  signs CDN links with an `ex` expiry about a day out, a cached copy keeps the links it arrived
  with, and OpenRouter answers a dead one with a 404 that fails the whole reply. Only a fetch
  re-signs them. Clips come from the message first,
  then each chain message nearest first. Chain turns memory lacks are slotted into
  `Conversation.entries` by snowflake id (before the first newer entry; id-less entries keep
  their place), so history stays chronological. This sends up to ten messages from people who
  never addressed the bot to OpenRouter, where one went before — the cost of answering a
  reply chain rather than a line.
- **A picture rides on the turn of the message it came with.** Attached to the question, the
  model couldn't tell who posted which. The message's own pictures stay on the question; a
  person's chain message becomes a user turn of parts (`name: text` plus `image_url` parts,
  built by `replied_turn(..., image_urls=)`), with `ambient.IMAGE_MARK` as the text when they
  typed nothing. A message already in memory gets a `with_images` *copy* of its turn — memory
  stays text-only, because CDN URLs expire. The bot's own messages are assistant turns and
  never carry one; assistant content can't. Anything reading history `content` must handle
  parts: `_content_chars` counts the text parts and leaves pictures uncounted.
- **`MAX_IMAGES` caps the whole request, inside `build_request`.** `cap_images` keeps the
  question's pictures first, then history turns newest to oldest, sends a repeated URL once,
  and strips the image parts of older turns past the cap while keeping their text. It runs
  after `fit_to_budget`, so a turn the budget dropped never uses up the cap — and
  `fit_to_budget` drops turns without a picture before turns with one, or a follow-up would
  lose the very picture it is about. `answer_mention` picks the image model when the
  question or any turn has a picture, and `find_image_source` gets the question's first,
  else the newest in the history (`history_image_urls`).
- **Ambient pictures sit on their record's turn too.** `images_for_reply`'s selection is
  unchanged (the target's, else the most recent record's, capped at `MAX_REPLY_IMAGES`);
  `image_source` returns *which record* that is, and `build_reply_history(..., image_record)`
  puts them on that turn by index, not by matching text. The instruction carries none.
- **The gate's wording is a file, not code, and so is the reply's.**
  `judge_template.md` holds a `# System` and a `# Template` section;
  `reply_template.md` holds `# Context` and `# Instruction` — what `AMBIENT_CONTEXT_NOTE`
  and `REPLY_INSTRUCTION` used to hold in the module. `parse_sections` splits on the
  headings asked for and nothing else, so a stray `#` in a hand-edited body stays part of
  that body; `parse_judge_file` also rejects a template with no `{transcript}`.
  Placeholders are **replaced, not `str.format`ed** — a hand-edited file may hold braces,
  and a stray one would otherwise raise. It is gitignored like
  `agent_context.md`, and `judge_template.example.md` is both the committed template and the
  fallback a fresh clone actually runs on, so an edit to the example changes behaviour for
  anyone who never made their own. Read at startup only, as `utf-8-sig` and stripped
  again in the parser — Notepad writes a BOM, and it would sit in front of the first
  heading and hide it, which reads as "no # system section".
- **The transcript marks who is a bot.** Without it a criterion like "the bot spoke
  recently" is unjudgeable: the gate sees display names and is told only `{summary}`, never
  the bot's name, so its own lines read as another person's. `speaker` tags them
  `(this bot)` and other bots `(a bot)`. The display name is flattened and capped like
  the message text is — it is written by whoever holds the account, so it can carry a
  newline or an impersonation of the marker. Records are buffered before the eligibility check,
  which is why the bot's own messages are in there at all.
- **The gate never sees `agent_context.md`.** It reasons entirely from
  `judge_template.md`, which therefore has to describe the bot as well as score it — that
  description is the highest-leverage knob there is, ahead of the threshold. A template
  naming only image lookups had the gate scoring a message about the bot at 0, reasoning
  that no image question had been asked. There is deliberately no second setting holding
  the description: one file, one prompt.
- **A wording change moved the gate further than a model change did.** Measured 2026-08-26
  with `agentic/tools/probe_gate.py`, eight transcripts, three trials: an opening sentence
  leading with image lookup had `google/gemini-2.5-flash-lite` scoring every non-image
  question 0 — a flat "not image-related" whatever else was in the file. Describing a
  channel member who *also* does image lookup, and saying outright that an unanswered
  question scores 60 with no image in sight, took `mistralai/mistral-nemo` from overlapping
  bands (a real question at 35, idle chatter at 40) to a clean +20 gap. Same model, same
  threshold. Reach for the description before reaching for a bigger model.
- **"Silence is the right answer far more often than not" is not free calibration.** It
  reads as licence to score 0 rather than to score honestly, and a gate that only ever
  answers 0 or 80 leaves the threshold nothing to do. The replacement says a low score is
  a different answer rather than a safe one, and points at the bands.
- **The gate is judged on separation, not on any single score.** What matters is whether
  every "should speak" transcript lands above every "should stay quiet" one; a model can
  use the whole range and still be useless if the two groups interleave. `probe_gate.py`
  drives the real `run_ambient` with the threshold pushed out of reach, so it scores
  without paying for replies, and reads the score back off the log line.
- **Some cheap models can't be gates at all.** `openai/gpt-oss-120b` and
  `z-ai/glm-5.3-flash` both reject `reasoning: {"enabled": false}` with a hard 400, the
  same way `google/gemini-3.7-flash` does. Probe before adopting.
- **Jokes are the criterion a cheap gate handles worst.** "Don't interrupt a working
  exchange" and "reply when the conversation sets up a joke" describe the same transcript,
  and flash-lite resolves the conflict toward silence on two runs in three even with an
  explicit carve-out. Nemo scored the same setups 65-70. A gate that is otherwise weaker
  can be the better one here.
- **The verdict format puts `SCORE` first.** `GATE_MAX_TOKENS` is 40, so a model that
  overruns on `REASON` loses whatever comes after it. Score first means a truncated reply
  costs the explanation; reason first means it costs the decision, and `parse_verdict`
  fails closed to 0 — silence that looks exactly like a considered 0.
- **The gate is text-only and the reply is not.** `openrouter/free` works for the judge at
  zero cost precisely because no image is sent; the no-free-vision finding above still
  binds the reply, which is why that side uses auto routing.
- **`silent=True` and `mention_author=False` on every ambient post.** The client sets
  `replied_user=True`, so a reference without the override pings someone who never asked.
  The degraded plain `send` carries an `<@id>` prefix, since without a reply header nothing
  else says who the bot is talking to; `silent=True` keeps that from buzzing anyone.
- **Ambient failures are silent, deliberately.** A user who @-mentions the bot deserves "my
  API key isn't working"; a channel that never asked deserves nothing. Both classify
  through `describe_chat_failure`; only the mention path posts the string.
- **A message arriving mid-evaluation doesn't cancel it.** `ambient_running` holds the
  channels with a judge or a reply in flight; `consider_ambient` schedules nothing for
  those. Cancelling instead would abort a running HTTP request on every new message and
  leave `AMBIENT_STALE_MESSAGES` deciding nothing. A mention interrupts by timestamp
  (`ambient_interrupted`), read just before posting, for the same reason.
- **Observe mode costs the same as running live.** It pays for the judge *and* the reply,
  and starts the cooldown, so the logged cadence matches what a live run would do.
  That's the point — you're reading what it would have said.
- **`check_bot.py` mutates module globals as it goes**, so a check appended at the end runs
  against whatever the last section left behind — `bot.user`, `answer_mention` and the
  feature flags are all swapped mid-file. Put a check beside the section whose state it
  needs, not at the bottom.
- **A check can't test an unset var, only a blank one.** `load_dotenv()` repopulates from
  the real `.env` on reload and skips only keys already present, so `reload_models` sets
  the blank string — the same `env_str` branch an absent key takes.
- **Checks import `bot.py`, which calls `load_dotenv()`, so a developer's `.env` steers
  them.** `AMBIENT_STRICT_CONTENT=true` in a real `.env` silently flipped four eligibility
  checks. Pin any flag a check depends on rather than trusting the default.
- **`bot.py` reads env at import time** (`os.environ[...]`). Importing it without
  `DISCORD_BOT_TOKEN` / `SERPAPI_KEY` set raises `KeyError`. Set dummies to import in tests.
- **Logging goes through a `QueueListener`** so disk writes never block the event loop, and
  the formatters redact `api_key=`/`token=` params — `SECRET_PARAM`. At the formatter, not
  at the call sites: nothing logs a full request URL today, but a single
  `raise_for_status()` would start, since aiohttp puts the URL in `ClientResponseError`. Don't switch to `basicConfig` — it
  double-formats every record through the QueueHandler.
- **Mention replies cost money, deliberately.** `openrouter/auto` routes to paid models;
  ~$0.0001–0.0008 per reply, logged per call. This was a considered switch away from
  free-only, not drift — see `plans/MENTION_AGENT_PLAN.md`. Don't "restore" the free-only guards.
- **`openrouter/free` has no reachable vision endpoint.** Text works at zero cost, but any
  image request 404s with "No endpoints available matching your guardrail restrictions and
  data policy" — that's `ChatNoEndpoints`. Tested against explicit free vision models
  (`gemma-4-31b-it:free`, `nemotron-nano-12b-v2-vl:free`) too; all refused. Vision is the
  entire reason auto routing is on.
- **`max_price` is a filter, not a cap that degrades gracefully.** Too low and OpenRouter
  404s rather than picking something cheaper. **The completion price binds, not the
  prompt price:** vision routes to models at $1.62–$5.00/M completion, so
  `OPENROUTER_MAX_PRICE=1` kills images while text still works. 5 covers everything seen
  so far; tested 1 (vision fails), 5 and 10 (both fine). Conversely, `max_price: 0` is what
  made the *free* router work on an account with a zero credit limit — without it, even
  free requests 404'd.
- **Every model setting is a fallback chain.** `env_models` parses a comma-separated
  list and appends `FREE_ROUTER_MODEL` last, so the final attempt costs nothing;
  `model_field` then sends `model` for one id and `models` for several. Verified live
  2026-08-22: a `models` array whose first entry is rate-limited is served by the second.
  Three limits — **the array takes at most 3 ids** (`MAX_FALLBACK_MODELS`; a fourth is a
  hard 400, and the appended free router counts toward it, so `env_models` truncates and
  says which ids it dropped), **an invalid model id is a hard 400, not a skipped entry**,
  and `route: "fallback"` is neither needed nor helpful (it 429'd where the bare array
  succeeded).
  **The media chains are the exception** (`free_last=False`): a router with no vision
  endpoint can only turn a busy paid model into `ChatNoEndpoints`, which reads to the user
  as "the admin misconfigured me". It is dropped from those chains even when inherited from
  `OPENROUTER_MODEL` — unless it is all a chain has, since nothing can serve an empty one.
  **Pictures and clips are configured apart** (`OPENROUTER_IMAGE_MODEL`,
  `OPENROUTER_AUDIO_MODEL`, both defaulting to `OPENROUTER_MEDIA_MODEL`): a model can see
  perfectly and still answer that it cannot listen, so the cheap one can keep the images
  while audio pays for a stronger one. `model_for` picks, and a clip wins over a picture
  when both arrive — audio is the narrower capability.
- **A leading `~` is OpenRouter's "latest" alias and is part of the id.**
  `~deepseek/deepseek-v4-flash-latest` resolves to a dated build; stripping the tilde
  gives "is not a valid model ID". Don't "clean" it out of a config value.
- **An account privacy policy shrinks the free pool to almost nothing.** With
  non-zero-retention providers disallowed, `openrouter/free` had exactly one endpoint
  permitted out of 18, and it was rate-limited on 5 of 5 attempts. `max_price: 0` then
  fails outright with `ChatNoEndpoints` naming the data policy — so the older
  "`max_price: 0` rescues the free router" finding only holds without such a policy.
  `/api/v1/models/user` returns the account-filtered catalogue and is the way to check.
- **The image model needs tool calling as well as vision.** `google/gemini-2.5-flash-image`
  has vision and no `tools`, so it would take the mention path and silently lose
  `find_image_source`. Check `supported_parameters` before pinning one.
- **Some newer endpoints refuse `reasoning: {"enabled": false}` outright.**
  `google/gemini-3.7-flash` — and so `~google/gemini-flash-latest`, which resolves to it —
  answers every request with a hard 400: reasoning is mandatory and cannot be disabled.
  `google/gemini-3.1-flash-lite` is worse — it accepts the flag, reasons anyway, and spends
  the whole `max_tokens` budget doing it, so an image request comes back with `content:
  null` and `finish_reason: "length"`. That is the empty-reply trap the flag exists to
  prevent, back again on a model that ignores it. Probe an id before adopting it.
- **Some models emit tool-call scaffolding as ordinary text.** `google/gemini-3.1-flash-lite`
  answered an image with a literal `tool_code print(find_image_source(...))` line — around a
  **Discord CDN URL it invented**, snowflakes and all — and `thinkingmachines/inkling-small`
  returned a raw function-call JSON blob the same way. There is no `tool_calls` field to
  parse; it is content, and `answer_mention` would post it verbatim. Seen on every trial for
  3.1-flash-lite, occasionally on the others.
- **Models differ a lot in how hard they lean into the persona, and that is not a defect.**
  `thinkingmachines/inkling-small` and `google/gemma-4-26b-a4b-it` both play its crude edge
  much harder than the Gemini models did. The edge is intended
  (`memory/persona-tone-is-intended.md`), so pick on capability and price, not on tone.
- **`xiaomi/mimo-v2.6-pro` replaced `mimo-v2.6-flash` for text, images and audio.** Measured
  2026-12-20 with `probe_media.py`, tools on. On the band image (6 trials) Flash invented a
  different subject almost every time and four times opened with a `name:` speaker prefix; Pro
  ran `find_image_source` on 4, described 2 and got one of those right. Audio 3/3 heard and
  source mode 3/3 called the tool on Pro, with `reasoning: {"enabled": false}` accepted. A
  crude roast request was answered all 3 times by Pro, with no softening; Flash once claimed
  there was no picture. About 3× Flash per token. Flash stays as the media fallback.
- **The account's zero-retention policy decides the shortlist.** Checked 2026-12-20 against
  `/api/v1/models/user`: every Google and Qwen audio model is excluded, which leaves only
  the MiMo family, `perceptron/perceptron-mk1.5`, `thinkingmachines/inkling-small`,
  `thinkingmachines/inkling` and `meta/muse-spark-open` with audio, vision and tools; the
  last two cost about 10× Flash. `xiaomi/mimo-v2.5` has left the catalogue, so it was taken
  out of the audio chain. `deepseek/deepseek-v4.1-flash` is the text fallback only: no audio
  input, and it scores below Flash with reasoning off.
- **`audio_tokens` is not a universal signal.** Gemini itemises it, `xiaomi/mimo-v2.5` and
  `thinkingmachines/inkling-small` report 0 while transcribing the clip correctly. Absence
  proves nothing about whether the audio arrived.
- **Reasoning tokens are billed out of `max_tokens`.** A thinking model will spend the
  whole budget and return empty `content` with `reasoning` populated. Every request sends
  `reasoning: {"enabled": false}`; that's what fixed the intermittent empty replies.
- **Token counts are estimates at 4 chars/token, and can't be anything better.** Auto
  routing spans models with different tokenizers, so `MAX_CONTEXT_TOKENS` trimming is
  approximate by design. Enforced inside `build_request`, not at the call site, so no
  future caller can route around it.
- **OpenRouter fetches image URLs server-side, and some hosts refuse it.** `python.org`
  returns 403 to their fetcher — it looks like a vision failure but isn't. Discord CDN URLs
  are fine; `raw.githubusercontent.com` is a good test host.
- **The client sets `allowed_mentions` so nothing in a match can ping.** Titles and
  snippets come from arbitrary web pages, so an `@everyone` in one would otherwise reach
  the whole server. `replied_user` stays on, which is what notifies whoever asked — and is
  why the ambient path has to override it per message.
- **The top link is put back after the model answers.** A source lookup is the link, and
  models paraphrase it away ("it's from Wikipedia"), so `answer_mention` appends
  `tools.top_link` when the reply doesn't already carry it. Prompting alone didn't hold.
- **Lens's 15s timeout is a hung-request backstop, not the expected duration.** SerpApi
  answers in 2-4s and the target is a reply inside ~5s; don't read 15 as a budget.
- **`count_newer` counts by message id, never by buffer length.** The deque stops growing
  once it is full, so a length comparison reads "nothing arrived" during exactly the burst
  `AMBIENT_STALE_MESSAGES` exists to catch.
- **`atexit` runs LIFO, and the `QueueListener`'s `stop()` depends on it.** `logging`
  registers its own shutdown when first imported, so the listener must register *after* it
  to drain the queue before the handlers underneath are closed.
- **Lens finding nothing and Lens finding nothing *linkable* are logged apart.** Both look
  like an empty result downstream and they need different digging.
- **`MentionThrottle` is per user because every other limit is account-wide.** The daily
  budget and the month's SerpApi quota are shared, so without a per-user window one person
  can spend the whole server's allowance.
- **`message.mentions` includes the replied-to author**, so a plain reply to one of the
  bot's own messages arrives looking like a mention. `mentions_bot()` checks the literal
  `<@id>` in the content instead — without that, every "thanks!" reply bought an API call.
- **`when_mentioned` makes every handled mention an unknown prefix command.** discord.py's
  default handler logs that at ERROR with a traceback, so `on_message` returns before
  `process_commands` once a mention is handled.

## Constraints on testing

- **The probe tools now run under a `__main__` guard — they didn't.** `probe_gate.py` and
  `probe_media.py` had their argparse and `asyncio.run(main())` at module level, so
  *importing* one to inspect its fixtures ran the whole probe and billed for it. Both are
  guarded now; keep it that way if you add another.

- **SerpApi free tier is 100 searches/month**, now shared between Lens and the agent's
  `search_web`. Every live call burns quota permanently. Prefer offline tests
  against fixture payloads; ask before spending live calls. ~6 were spent on 2026-08-03
  debugging the request contract.
- **SauceNAO free tier is 100/day, 6 per 30s** — cheaper to exercise, but still shared.
- **OpenRouter calls bill per request** (~$0.0001–0.0008). Cheap, but check before running
  a loop. Offline checks cover the request body, error mapping and throttle without a key.
- **Every check script ends in `sys.exit()`, so anything appended after it never runs.**
  It exits 0 while the new checks sit there dead, and the total moves by exactly nothing.
  Add checks above the summary print.
- **Checks live in `agentic/checks/`** — see its README. No pytest; plain scripts that
  print `N passed, M failed`. Run them from the repo root with the venv python and no
  arguments. Add to them rather than writing throwaway scripts elsewhere.
- Local venv at `.venv` (gitignored), discord.py 2.7.1. The folder is synced between
  machines, so one may have its own `venv-<computer name>` instead; the startup scripts
  prefer it, and the checks run under whichever venv that machine has.

## Conventions

- READMEs end with this AI disclosure line:
  `*This project was built with AI code development tools ([Claude Code](https://www.anthropic.com/claude-code)).*`
- **Prompt wording never goes in the code.** Anything the model reads as instruction or
  persona — a system prompt, a context note, the sentence that tells it how to behave —
  lives in a `.md` file the bot reads at startup, never as a string constant in a `.py`.
  Tuning wording is not editing code and must not need a commit or a diff review; a
  constant in a module also can't be swapped per deployment. Each such file is gitignored
  with a committed `.example.md` beside it that a fresh clone falls back to
  (`agent_context.md`, `judge_template.md`, `reply_template.md`). Adding a new prompt means
  adding a new file and a `*_FILE` env var, not a new constant. Short fixed strings the
  *transcript* is built from — the attachment marks, the speaker tags — are formatting the
  code owns, not wording addressed to the model.
- **Code comments are short.** One line, why not what, only where the code can't say it
  itself. No comment beats a redundant one. A docstring says what a thing is; what it is
  for goes here. Don't write documentation in the code — it goes here or in a README.
  `agentic/tools/check-comments.mjs` measures it; the audit below runs it.
- `.env.example` and `agent_context.example.md` are committed templates for gitignored
  files. Add new vars to the example with a comment explaining what each one buys you.
  `agent_context.md` is deliberately *not* a copy of its example — don't sync them.
- **Memories go in `agentic/memory/`**, never in a per-session store outside the repo —
  one file per fact, linked from `memory/MEMORY.md`. They're published like everything
  else here, so write the rule, not who asked for it or when.
- Keep this document lean. Information has to earn its place: no change logs, no reasoning
  narratives, no restating the README or the code.


## Finishing a change

! **Audit findings and fixes.** The audit (step 3) and PII sweep (step 4) find and report;
they do not fix on their own:

- Present findings as a **numbered list, highest → lowest priority**, each labelled **High**
  (security, data loss, broken) / **Medium** (wrong in some cases, real risk) / **Low** (minor,
  style, convention) / **Info** (observation, may need no change), with location, what's wrong
  and a suggested fix.
- **Stop and wait for the user to name the numbers to fix.** Apply exactly those (the suggested
  fix unless they change it), then **verify each**: re-run the check that found it or add one,
  then the step 1 checks and harnesses. Report each number fixed and verified, or why not.
  Then re-run steps 2 (lint comments), 3 (audit) and 4 (PII sweep) over the fix edits, before
  step 5 (commit message).
- **A fix that changes a persona or prompt file, the README, or other text the user wrote is
  listed, not applied,** unless the user names it (see [[never-revert-a-users-edit]]).
- **"Audit + fix + verify" asked, or autonomous mode → no wait:** apply every suggested fix,
  verify each, report the numbered list with each outcome. Still not permission to commit
  ([[confirm-before-git-write]]).

Sequence is **change → verify → lint comments → audit → PII sweep → commit message**. Never
reorder it: the audit can move the diff, and a message written before it describes work that
no longer matches.

1. **Verify.** Syntax-check what was touched (`node --check`, `bash -n`). Run the
   check scripts in `agentic/checks/` that cover the area (see its README). The
   `live_*` scripts there and the `probe_*` scripts in `agentic/tools/` spend real
   money, so run them only with the user's OK. Where a mechanism is new and
   cheap to exercise, prove it in isolation rather than asserting it works — a
   throwaway script in the scratchpad beats a claim in a commit message.
2. **Lint comments.** `node agentic/tools/check-comments.mjs .` — bare, it only checks
   lines changed since the base, so give it a path to audit the tree. Must be clean. It
   scans `.py`, `.mjs`, `.js`, `.ts`, `.cs` and `.ps1` and never `.md`, so docs are not
   machine checked. Then read every comment the diff touches by hand: the script catches
   wording and run length, not whether a comment states *why* or has gone stale.
3. **Audit.** Re-read the diff for errors, against each of:

   - Security: injection, path traversal, unsafe deserialization, OWASP top 10.
   - Efficiency: N+1, unnecessary allocations, redundant I/O, blocking async calls.
   - Race conditions in event handlers and concurrent operations.
   - Filesystem operations have proper safety checks.
   - API endpoints: authorization and input validation gaps.
   - Process spawning: ¬ shell command strings; every child has a timeout and a
     kill-the-tree path; ¬ unbounded fan-out.

   Then re-run the checks; a count quoted in a doc is a claim like any other.
4. **PII sweep.** Its own step, run after the audit has settled the diff — never folded
   into the audit and never skipped, including for docs-only changes. **The repo is
   public and anything committed stays published**, and `agentic/` ships inside it, so
   every file there is world-readable once pushed. Sweep the whole tracked tree,
   ¬ only the diff, and read *everything* the commit touches, not just code: comments,
   `agentic/` docs, memories, tool scripts, test fixtures, and the
   commit message itself. Remove or rewrite generic:

   - **Personal identifiers** — account names, usernames, real names, email addresses,
     tokens and keys, and verbatim quotes of the user — ¬ even paraphrased close.
   - **Unique system references** — host paths, home paths, IPs, hostnames, UNC and
     share names, port numbers tied to this install, drive letters, device and OS
     details, machine names.
   - **Anything sourced from a gitignored location** — `.env`, `agent_context.md`,
     `judge_template.md`, `reply_template.md` and the `*.log` files are invisible to git
     but *not* invisible to a copy-paste: keys and tokens, server, channel and user IDs,
     persona and prompt text, and anything the bot logged or said in a real channel —
     including as a test fixture.

   ! Scripts and harnesses resolve the repo root from their own location — never
   hardcode a host path into one, and never use real log or chat content as a fixture.
   ! **The commit is the moment this becomes irreversible** — git history keeps what a
   later commit deletes, so the sweep belongs *before* it, ¬ after someone notices. A
   grep for the obvious markers is a starting point, not the sweep — it cannot catch a
   paraphrased chat or a name that reads as ordinary prose. Full rule:
   `agentic/memory/wherefrom-project.md`.
5. **Commit message.** Provide it; **do not commit.** The user commits by hand after
   testing.

**The commit message describes the diff and nothing else.**

## Status

**Search path verified live** (2026-08-03): `perform_search` returns a correctly formatted
embed against the real SerpApi. Error classification (quota / auth / no-results / bad URL)
is unit-tested offline. The SauceNAO fallback landed after that and has **not** been
verified live.

**@-mention chat is built and works live** (`chat_agent.py`, `plans/MENTION_AGENT_PLAN.md`).
855 offline checks (192 `chat_agent`, 264 `bot.py` wiring against faked messages, 36
`web_search`, 68 `page_reader`, 295 `ambient`), plus both paths verified end-to-end
against the real API — text and an image correctly described, $0.0001–0.002 a reply. `agent_context.md` is read
at startup only — there is deliberately no reload command, so a personality edit needs a
restart.

**Ambient replies are built, offline-verified, and the gate is calibrated** (2026-08-26):
`ambient.py` plus its `bot.py` wiring, 295 checks covering the buffer, every named refusal,
the debounce and its deadline, verdict parsing, reply shaping, the gate prompt file and both
mid-flight aborts. The gate itself has now been run against real models through the real
`run_ambient` — `agentic/tools/probe_gate.py`, eight transcripts with known answers — and
`mistralai/mistral-nemo` separates them by 20 points on the current template, which puts
`AMBIENT_THRESHOLD=50` (set in `.env`; the code default is 70) in the middle of the gap rather than on a guess. The *reply* half
has now posted in a real channel (2026-09-11), which is how the double-answer above was
found; the one-post-per-message rule that came out of it is offline-verified only.

**`search_web` and `read_page` are offline-verified only** (2026-08-16): request contract,
error mapping, redirect and address guards, rationing and the dispatcher are all covered
against fakes. The *extractor* has been run against real HTML (Wikipedia, BBC News, the
Python docs) and reads them cleanly. Still unproven: SerpApi's `engine=google` response
shape — `answer_box` / `knowledge_graph` come from the docs, not an observed payload — and
`fetch_page` end to end through aiohttp, since the real-HTML run went through `urllib` and
`read_html` directly. One live SerpApi call would settle the first.

**Partly run against real Discord.** Gateway login and the ambient reply path are proven
live (2026-09-11). These remain unproven: `tree.sync()` slash-command registration, the
context-menu entry appearing under Apps, the `?sauce` reply trigger, and every mention path.
Exercising them on a test server is the next thing to do.

## Backlog

Unbuilt proposals are listed in `IDEAS.md`; the ones worth building have a plan in
`plans/`, which is where the design and its rejected alternatives live.

- Further engines (Yandex, TinEye) behind the same normalised match shape.
- Per-server API key configuration.
- Caching recent lookups so a repeat image doesn't spend quota.
- NSFW handling. `sauce_search.py` sends `hide=0`, disabling SauceNAO's own filtering, so
  booru sources aren't silently dropped.
