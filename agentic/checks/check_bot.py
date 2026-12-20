"""Offline checks for the bot.py mention wiring. Fakes discord objects."""
import asyncio, base64, os, sys, types
from pathlib import Path

repo = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo))
os.environ.setdefault("DISCORD_BOT_TOKEN", "d")
os.environ.setdefault("SERPAPI_KEY", "d")
os.environ["LOG_FILE"] = "none"
os.environ["OPENROUTER_API_KEY"] = "sk-test"

import bot as B
import chat_agent as CA

ok, fail = 0, 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1
    else:
        fail += 1
        print(f"  FAIL: {label}")

def img_part(url): return {"type": "image_url", "image_url": {"url": url}}
def text_part(text): return {"type": "text", "text": text}
def text_of(turn):
    c = turn["content"]
    return c if isinstance(c, str) else "".join(p["text"] for p in c if p["type"] == "text")

BOT_ID = 4242
B.bot._connection.user = types.SimpleNamespace(id=BOT_ID, bot=True,
                                              display_name="wherefrom")


class Msg:
    """Minimal stand-in for discord.Message."""
    def __init__(self, content, author_id=1, author_bot=False, attachments=(),
                 mentions=None, mention_everyone=False, reference=None, channel_id=10):
        self.content = content
        # to_record reads the rendered form, where mentions are already names.
        self.clean_content = content
        self.id = 500
        self.author = types.SimpleNamespace(id=author_id, bot=author_bot,
                                            display_name=f"user{author_id}")
        self.attachments = list(attachments)
        self.mentions = mentions if mentions is not None else []
        self.mention_everyone = mention_everyone
        self.reference = reference
        self.channel_id = channel_id
        self.guild = None
        self.replies, self.reactions = [], []


class Replied(B.discord.Message):
    """A stand-in for the message a reply points at. clean_content on a real one
    wants the whole connection state, so here it is the text as given."""
    clean_content = property(lambda self: self.content)


def replied_message(id=450, attachments=(), author_id=BOT_ID, text="",
                    display_name=None):
    m = Replied.__new__(Replied)
    m.author = types.SimpleNamespace(id=author_id, bot=author_id == BOT_ID,
                                     display_name=display_name or f"user{author_id}")
    m.attachments = list(attachments)
    m.content = text
    m.id = id
    m.reference = None
    return m


def bot_message(id=450, attachments=()):
    """A message authored by the bot, as `reference.resolved` would give it."""
    return replied_message(id=id, attachments=attachments)


def ref(resolved=None, message_id=None):
    return types.SimpleNamespace(resolved=resolved, message_id=message_id)


MENTION = f"<@{BOT_ID}>"
NICK = f"<@!{BOT_ID}>"

# --- mention detection: content, not the mentions array ---
check("plain mention detected", B.mentions_bot(Msg(f"{MENTION} hello")))
check("nickname form detected", B.mentions_bot(Msg(f"{NICK} hello")))
check("no mention -> False", not B.mentions_bot(Msg("hello")))
# The regression: Discord lists the replied-to author in `mentions`.
reply_to_bot = Msg("thanks!", mentions=[types.SimpleNamespace(id=BOT_ID)])
check("reply to bot is NOT a mention", not B.mentions_bot(reply_to_bot))
check("other user's mention ignored", not B.mentions_bot(Msg("<@999> hi")))

# --- stripping ---
check("mention stripped", B.strip_bot_mention(Msg(f"{MENTION} what is this")) == "what is this")
check("trailing mention stripped", B.strip_bot_mention(Msg(f"hey {NICK}")) == "hey")
check("bare mention -> empty", B.strip_bot_mention(Msg(MENTION)) == "")

# --- handle_mention gating, without touching the network ---
calls = []
audio_calls = []
names_seen = []
answer_ok = True
async def fake_answer(question, image_urls, history=None, who="someone", audio=(),
                      names=()):
    calls.append((question, list(image_urls), list(history or [])))
    audio_calls.append(list(audio))
    names_seen.append(list(names))
    return ("answer", answer_ok)
real_answer_mention = B.answer_mention
B.answer_mention = fake_answer

class FakeTyping:
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

async def run(msg):
    async def fetch(mid):
        raise B.discord.NotFound(types.SimpleNamespace(status=404, reason="Not Found"), "gone")
    msg.channel = types.SimpleNamespace(id=msg.channel_id, typing=lambda: FakeTyping(),
                                        fetch_message=fetch, __str__=lambda s: "chan")
    async def reply(content): msg.replies.append(content)
    async def react(emoji): msg.reactions.append(emoji)
    msg.reply, msg.add_reaction = reply, react
    return await B.handle_mention(msg)

def fresh_throttle(limit=4):
    B.mention_throttle = B.MentionThrottle(limit)

def fresh_memory(turns=10):
    B.conversations = B.Conversation(turns, 1800)

fresh_throttle(); fresh_memory()
calls.clear()
m = Msg(f"{MENTION} hello there")
check("mention handled", asyncio.run(run(m)) is True)
check("question carries the speaker, not the mention", calls == [("user1: hello there", [], [])])
check("reply sent", m.replies == ["answer"])

calls.clear(); fresh_memory()
check("bot author ignored", asyncio.run(run(Msg(f"{MENTION} hi", author_bot=True))) is False)
check("no API call for bot author", calls == [])

calls.clear()
check("@everyone ignored", asyncio.run(run(Msg(f"{MENTION} hi", mention_everyone=True))) is False)
check("no API call for @everyone", calls == [])

# The mentions array still isn't trusted - only a real reference counts.
calls.clear()
check("bare mentions-array entry ignored",
      asyncio.run(run(Msg("thanks!", mentions=[types.SimpleNamespace(id=BOT_ID)]))) is False)
check("no API call for a phantom mention", calls == [])

# --- replying to the bot continues the conversation without an @ ---
calls.clear(); fresh_throttle(); fresh_memory()
check("reply to bot handled",
      asyncio.run(run(Msg("what about the other one?", reference=ref(resolved=bot_message())))) is True)
check("reply forwarded", calls == [("user1: what about the other one?", [], [])])

calls.clear()
other = replied_message(id=600, author_id=999)
check("reply to someone else ignored",
      asyncio.run(run(Msg("ok", reference=ref(resolved=other)))) is False)
check("no API call for a reply to someone else", calls == [])

calls.clear()
check("unresolvable reference ignored",
      asyncio.run(run(Msg("ok", reference=ref(resolved=None, message_id=1)))) is False)

# bare mention -> canned reply, no spend
calls.clear()
fresh_throttle()
m = Msg(MENTION)
asyncio.run(run(m))
check("bare mention gets canned reply", m.replies == [B.NO_QUESTION_REPLY])
check("bare mention spends nothing", calls == [])

# image with no text -> default question
calls.clear()
fresh_throttle(); fresh_memory()
img = types.SimpleNamespace(url="https://cdn/x.png", filename="x.png", content_type="image/png")
asyncio.run(run(Msg(MENTION, attachments=[img])))
check("image-only uses default question",
      calls == [(f"user1: {B.DESCRIBE_IMAGE_QUESTION}", ["https://cdn/x.png"], [])])

# A voice note with nothing typed is a question, not an empty mention.
calls.clear(); audio_calls.clear()
fresh_throttle(); fresh_memory()
voice = types.SimpleNamespace(url="https://cdn/v.ogg", filename="v.ogg",
                              content_type="audio/ogg", size=1000)
asyncio.run(run(Msg(MENTION, attachments=[voice])))
check("a voice note alone reaches the model",
      calls == [(f"user1: {B.DESCRIBE_AUDIO_QUESTION}", [], [])])
check("the clip travels with it", audio_calls == [[("https://cdn/v.ogg", "ogg")]])

# Audio keeps the tools: the refusals turned out to be intermittent and
# model-dependent, not caused by the tool list.
_asked = {}
_seen = []
async def spy_ask(session, context, question, **kw):
    _seen.append((context, question, kw))
    _asked.update(kw)
    return CA.ChatReply("ok", "m/1", 0.0)
# answer_mention hands bot.session to ask; the spy ignores it, but it must exist.
B.bot.session = None
_real_ask, B.ask = B.ask, spy_ask
_real_fetch, B.fetch_audio = B.fetch_audio, lambda clips: _fake_fetch(clips)
async def _fake_fetch(clips): return [("BASE64", f) for _, f in clips]

asyncio.run(real_answer_mention("q", [], None, "someone", [("https://cdn/v.ogg", "ogg")]))
check("a clip takes one call", len(_seen) == 1)
check("audio keeps the tools", _asked["tools"] != ())
check("audio keeps the runner", _asked["tool_runner"] is not None)
check("the clip travels with them", _asked["audio"] == [("BASE64", "ogg")])

# Both at once travel in one call, tools and all.
_seen.clear(); _asked.clear()
asyncio.run(real_answer_mention("q", ["https://cdn/x.png"], None, "someone",
                                [("https://cdn/v.ogg", "ogg")]))
check("an image and a clip take one call", len(_seen) == 1)
check("the clip is not described into the question", _seen[0][1] == "q")
check("both attachments travel together",
      _asked["audio"] == [("BASE64", "ogg")] and _asked["image_urls"] == ["https://cdn/x.png"])
check("and they keep the tools", _asked["tools"] != ())

# A picture only in the history still picks the image model and feeds the tool.
_hist_only = [{"role": "user", "content": [text_part("alpha: look"), img_part("https://cdn/h.png")]}]
_picked = {}
async def _spy_hist(session, context, question, **kw):
    _picked.update(kw)
    return CA.ChatReply("ok", "m/1", 0.0)
_spy_ask_before, B.ask = B.ask, _spy_hist
_tools_made = []
_RealTools = B.AgentTools
class _SpyTools(_RealTools):
    def __init__(self, image_url, *a, **k):
        _tools_made.append(image_url)
        super().__init__(image_url, *a, **k)
B.AgentTools = _SpyTools
asyncio.run(real_answer_mention("q", [], _hist_only))
check("a history-only picture picks the image model", _picked["model"] == B.OPENROUTER_IMAGE_MODEL)
check("a history-only picture feeds the tool", _tools_made[-1] == "https://cdn/h.png")
_two = [{"role": "user", "content": [text_part("a"), img_part("https://cdn/old.png")]},
        {"role": "user", "content": [text_part("b"), img_part("https://cdn/new.png")]}]
asyncio.run(real_answer_mention("q", [], _two))
check("the tool takes the nearest history picture", _tools_made[-1] == "https://cdn/new.png")
asyncio.run(real_answer_mention("q", ["https://cdn/q.png"], _two))
check("the question's own picture beats the history's", _tools_made[-1] == "https://cdn/q.png")
B.AgentTools = _RealTools
B.ask = _spy_ask_before
_asked.clear()
asyncio.run(real_answer_mention("q", [], None, "someone"))
check("no audio keeps the tools", _asked["tools"] != ())
B.ask, B.fetch_audio = _real_ask, _real_fetch

calls.clear(); audio_calls.clear()
fresh_throttle(); fresh_memory()
doc = types.SimpleNamespace(url="https://cdn/n.pdf", filename="n.pdf",
                            content_type="application/pdf", size=1000)
asyncio.run(run(Msg(MENTION, attachments=[doc])))
check("a document alone is still an empty mention", calls == [])

# non-image attachments are not sent
calls.clear()
fresh_throttle(); fresh_memory()
doc = types.SimpleNamespace(url="https://cdn/x.pdf", filename="x.pdf", content_type="application/pdf")
asyncio.run(run(Msg(f"{MENTION} look", attachments=[doc])))
check("non-image attachment dropped", calls == [("user1: look", [], [])])

# --- images on the replied-to message are picked up ---
def bot_message_with(images=(), author_id=BOT_ID, text=""):
    return replied_message(id=501, attachments=images, author_id=author_id, text=text)

calls.clear(); fresh_throttle(); fresh_memory()
old = bot_message_with([img], author_id=777)          # someone else's image
asyncio.run(run(Msg(f"{MENTION} where is this from", reference=ref(resolved=old))))
check("a replied-to image rides on its own turn, not the question",
      calls == [("user1: where is this from", [],
                 [{"role": "user", "content": [text_part(f"user777: {B.IMAGE_MARK}"),
                                               img_part("https://cdn/x.png")]}])])

calls.clear(); fresh_throttle(); fresh_memory()
own = types.SimpleNamespace(url="https://cdn/mine.png", filename="mine.png", content_type="image/png")
asyncio.run(run(Msg(f"{MENTION} compare", attachments=[own], reference=ref(resolved=old))))
check("own image stays on the question, the replied-to one on its turn",
      calls[0][1] == ["https://cdn/mine.png"]
      and calls[0][2][0]["content"][1] == img_part("https://cdn/x.png"))

calls.clear(); fresh_throttle(); fresh_memory()
asyncio.run(run(Msg(f"{MENTION} again", attachments=[img], reference=ref(resolved=old))))
check("an image posted again is handed over on both, and build_request keeps it on the question only",
      calls[0][1] == ["https://cdn/x.png"] and len(calls[0][2]) == 1
      and B.history_image_urls(calls[0][2]) == ["https://cdn/x.png"]
      and CA.history_image_urls(CA.build_request("c", "q", "m/1", 50, calls[0][1],
                                                 history=calls[0][2])["messages"][1:-1]) == [])

# --- the message being replied to is context, even when memory never saw it ---
calls.clear(); fresh_throttle(); fresh_memory()
unprompted = replied_message(id=700, text="I said this unprompted")
asyncio.run(run(Msg("what did you mean?", reference=ref(resolved=unprompted))))
check("a reply to an unremembered bot message carries it",
      calls[0][2] == [{"role": "assistant", "content": "I said this unprompted"}])

calls.clear(); fresh_throttle(); fresh_memory()
B.conversations.remember(10, "assistant", "I said this unprompted", message_id=700)
asyncio.run(run(Msg("what did you mean?", reference=ref(resolved=unprompted))))
check("a message already in memory isn't sent twice",
      [m["content"] for m in calls[0][2]] == ["I said this unprompted"])

calls.clear(); fresh_throttle(); fresh_memory()
someone = replied_message(id=701, author_id=888, text="the thing being asked about",
                          display_name="bravo")
asyncio.run(run(Msg(f"{MENTION} is that right", reference=ref(resolved=someone))))
check("a reply to someone else carries their message, named",
      calls[0][2] == [{"role": "user", "content": "bravo: the thing being asked about"}])

calls.clear(); fresh_throttle(); fresh_memory()
imageonly = replied_message(id=702, attachments=[img], text="")
asyncio.run(run(Msg(f"{MENTION} where from", reference=ref(resolved=imageonly))))
check("an image-only replied message adds no empty turn", calls[0][2] == [])

# --- the reply chain: every message up the thread, pictures included ---
import logging
from collections import deque

def linked(*parents):
    """Messages chained oldest first; each one replies to the one before it."""
    for older, newer in zip(parents, parents[1:]):
        newer.reference = ref(resolved=older, message_id=older.id)
    return parents[-1]

def fake_channel(fetch=None):
    async def never(mid): raise AssertionError("fetched instead of using the chain")
    return types.SimpleNamespace(id=10, fetch_message=fetch or never)

photo = replied_message(id=100, attachments=[img], author_id=888, text="look at this",
                        display_name="alpha")
answer_msg = replied_message(id=101, text="a cat probably")
tip = linked(photo, answer_msg)

calls.clear(); names_seen.clear(); fresh_throttle(); fresh_memory()
asyncio.run(run(Msg("tell me more", reference=ref(resolved=tip, message_id=101))))
check("a chain image lands on its own turn, not the question", calls[0][1] == [])
check("the chain is sent as history, oldest first, the picture on alpha's turn",
      calls[0][2] == [{"role": "user", "content": [text_part("alpha: look at this"),
                                                   img_part("https://cdn/x.png")]},
                      {"role": "assistant", "content": "a cat probably"}])
check("the names to strip cover the speaker, the chain and nobody else",
      set(names_seen[0]) == {"user1", "alpha", "user4242"})

# Memory and chain merge by message id, not by arrival.
calls.clear(); fresh_throttle(); fresh_memory()
B.conversations.remember(10, "user", "older", message_id=90)
B.conversations.remember(10, "assistant", "no id", message_id=None)
B.conversations.remember(10, "assistant", "newer", message_id=110)
middle = replied_message(id=100, author_id=888, text="between", display_name="alpha")
asyncio.run(run(Msg(f"{MENTION} and this", reference=ref(resolved=middle))))
check("a chain turn lands before the first newer memory entry",
      [m["content"] for m in calls[0][2]] == ["older", "no id", "alpha: between", "newer"])

calls.clear(); fresh_throttle(); fresh_memory()
B.conversations.remember(10, "assistant", "a cat probably", message_id=101)
asyncio.run(run(Msg("more?", reference=ref(resolved=tip, message_id=101))))
check("a known chain turn isn't sent twice, an unknown one is added",
      [text_of(m) for m in calls[0][2]] == ["alpha: look at this", "a cat probably"])

# A remembered turn gets its pictures on a copy; memory stays text-only.
calls.clear(); fresh_throttle(); fresh_memory()
B.conversations.remember(10, "user", "alpha: look at this", message_id=100)
asyncio.run(run(Msg("more?", reference=ref(resolved=tip, message_id=101))))
check("a known turn gets the pictures on a copy",
      calls[0][2][0]["content"] == [text_part("alpha: look at this"),
                                    img_part("https://cdn/x.png")])
check("memory itself is untouched",
      B.conversations.history(10)[0] == {"role": "user", "content": "alpha: look at this"})

# The bot's own message with a picture sends no picture.
calls.clear(); fresh_throttle(); fresh_memory()
own_pic = replied_message(id=120, attachments=[img], text="here you go")
asyncio.run(run(Msg("more?", reference=ref(resolved=own_pic))))
check("a bot-authored chain message carries no image",
      calls[0][1] == [] and calls[0][2] == [{"role": "assistant", "content": "here you go"}])

calls.clear(); fresh_throttle(); fresh_memory()
silent = replied_message(id=99, attachments=[img], author_id=888, text="")
asyncio.run(run(Msg("more?", reference=ref(resolved=linked(silent, answer_msg)))))
check("a chain message with no text keeps a turn, marked, with its picture",
      calls[0][1] == []
      and calls[0][2][0]["content"] == [text_part(f"user888: {B.IMAGE_MARK}"),
                                        img_part("https://cdn/x.png")]
      and calls[0][2][1]["content"] == "a cat probably")

# Walking stops at a loop, at the limit, at a gap and at a forward.
loop_a = replied_message(id=1, author_id=888, text="a")
loop_b = replied_message(id=2, author_id=888, text="b")
loop_a.reference = ref(resolved=loop_b, message_id=2)
loop_b.reference = ref(resolved=loop_a, message_id=1)
start = Msg("x", reference=ref(resolved=loop_b, message_id=2))
start.channel = fake_channel()
check("a cycle ends the walk", [m.id for m in asyncio.run(B.reply_chain(start))] == [2, 1])

long_run = [replied_message(id=200 + i, author_id=888, text="t") for i in range(6)]
start = Msg("x", reference=ref(resolved=linked(*long_run)))
start.channel = fake_channel()
check("the limit ends the walk", len(asyncio.run(B.reply_chain(start, 3))) == 3)
check("the walk is nearest first",
      [m.id for m in asyncio.run(B.reply_chain(start, 3))] == [205, 204, 203])
check("the default limit is the constant",
      len(asyncio.run(B.reply_chain(start))) == min(6, B.MAX_REPLY_CHAIN))

gone = Msg("x", reference=ref(resolved=None, message_id=5))
async def not_found(mid):
    raise B.discord.NotFound(types.SimpleNamespace(status=404, reason="Not Found"), "gone")
gone.channel = fake_channel(not_found)
check("an unfetchable parent ends the walk", asyncio.run(B.reply_chain(gone)) == [])

fwd = Msg("x", reference=types.SimpleNamespace(
    resolved=photo, message_id=None, type=B.discord.MessageReferenceType.forward))
check("a forward isn't walked", asyncio.run(B.reply_chain(fwd)) == [])

# The client's cache answers before a fetch does.
cached = replied_message(id=77, author_id=888, text="cached")
B.bot._connection._messages = deque([cached])
via_cache = Msg("x", reference=ref(resolved=None, message_id=77))
via_cache.channel = fake_channel()
check("a cached parent is used without a fetch",
      asyncio.run(B.reply_chain(via_cache)) == [cached])
B.bot._connection._messages = None
# A cached message is only as good as the signed links on it.
import time as _time
def signed(offset):
    return f"https://cdn/p.png?ex={int(_time.time() + offset):x}&is=1&hm=2"

def cached_parent(*urls, id=78):
    atts = [types.SimpleNamespace(url=u, filename="p.png", content_type="image/png") for u in urls]
    return replied_message(id=id, attachments=atts, author_id=888, text="cached")

def walk_cached(parent):
    B.bot._connection._messages = deque([parent])
    fetched = []
    async def fetch(mid):
        fetched.append(mid)
        return replied_message(id=mid, author_id=888, text="fetched")
    start = Msg("x", reference=ref(resolved=None, message_id=parent.id))
    start.channel = fake_channel(fetch)
    got = asyncio.run(B.reply_chain(start))
    B.bot._connection._messages = None
    return got, fetched

fresh = cached_parent(signed(3600))
got, fetched = walk_cached(fresh)
check("a cached parent with fresh links is used without a fetch", got == [fresh] and fetched == [])
got, fetched = walk_cached(cached_parent(signed(-3600)))
check("a cached parent with an expired link is fetched instead",
      fetched == [78] and got[0].content == "fetched")
got, fetched = walk_cached(cached_parent(signed(B.ATTACHMENT_EXPIRY_MARGIN - 60)))
check("a link about to expire counts as expired", fetched == [78])
got, fetched = walk_cached(cached_parent(signed(3600), signed(-3600)))
check("one expired link among several is enough to fetch", fetched == [78])
plain = cached_parent("https://cdn/p.png", "https://cdn/p.png?ex=zz&is=1")
got, fetched = walk_cached(plain)
check("links without a readable expiry count as fresh", got == [plain] and fetched == [])
bare = cached_parent()
got, fetched = walk_cached(bare)
check("a cached parent with no attachments is used without a fetch",
      got == [bare] and fetched == [])

# Discord's inlined copy sits on a cached message just as long, so it expires too.
def walk_inlined(url):
    inlined = cached_parent(url, id=79)
    middle = replied_message(id=80, author_id=888, text="no picture")
    middle.reference = ref(resolved=inlined, message_id=79)
    fetched = []
    async def fetch(mid):
        fetched.append(mid)
        return replied_message(id=mid, author_id=888, text="fetched")
    middle.channel = fake_channel(fetch)
    start = Msg("x", reference=ref(resolved=middle, message_id=80))
    start.channel = fake_channel(fetch)
    return inlined, asyncio.run(B.reply_chain(start)), fetched

inlined, got, fetched = walk_inlined(signed(3600))
check("an inlined parent with a fresh link is used without a fetch",
      got[1] is inlined and fetched == [])
inlined, got, fetched = walk_inlined(signed(-3600))
check("an inlined parent with an expired link is fetched instead",
      fetched == [79] and got[1].content == "fetched")

# Only a message meant for the bot pays for the walk past the first hop.
def walk_handled(text, limit=4):
    fetched = []
    async def fetch(mid):
        fetched.append(mid)
        parent = replied_message(id=mid, author_id=888, text=f"line {mid}")
        parent.reference = ref(message_id=mid - 1) if mid > 301 else None
        parent.channel = fake_channel(fetch)
        return parent
    tip = asyncio.run(fetch(305))
    fetched.clear()
    fresh_throttle(limit); fresh_memory(); calls.clear()
    handled = asyncio.run(run(Msg(text, reference=ref(resolved=tip, message_id=305))))
    return handled, fetched

handled, fetched = walk_handled("ok")
check("a reply between other people walks no further than its parent",
      handled is False and fetched == [])
handled, fetched = walk_handled(f"{MENTION} thoughts?")
check("a mention walks the rest, fetching each message once",
      handled is True and fetched == [304, 303, 302, 301])
check("the whole chain reaches the model, oldest first",
      [text_of(t) for t in calls[0][2]] == [f"user888: line {n}" for n in range(301, 306)])
handled, fetched = walk_handled(f"{MENTION} thoughts?", limit=0)
check("a throttled mention doesn't walk the chain", handled is True and fetched == [])

# A label the model copies from the history never reaches the channel or memory.
class LogTap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, record): self.lines.append(record.getMessage())
tap = LogTap()
B.log.addHandler(tap)
B.answer_mention = real_answer_mention
_model_says = {"text": ""}
async def echo_ask(session, context, question, **kw):
    return CA.ChatReply(_model_says["text"], "m/1", 0.0)
B.bot.session = None
_real_ask, B.ask = B.ask, echo_ask
bravo_msg = replied_message(id=300, author_id=999, text="hello", display_name="bravo")

def labelled(said_text, speaker_msg=None):
    fresh_throttle(); fresh_memory(); tap.lines.clear()
    _model_says["text"] = said_text
    m = Msg(f"{MENTION} hi", reference=ref(resolved=speaker_msg) if speaker_msg else None)
    asyncio.run(run(m))
    return m.replies[0], B.conversations.history(10)[-1]["content"]

posted, remembered_turn = labelled("user1: **bravo (replying to you):** the answer", bravo_msg)
check("the posted reply has no label", posted == "the answer")
check("the remembered reply has no label either", remembered_turn == "the answer")
check("a strip is logged, without the text",
      "Stripped a speaker label from the reply" in tap.lines
      and not any("the answer" in line for line in tap.lines))
posted, _ = labelled("wherefrom:\nthe answer")
check("the bot's own name is stripped, newline kept out", posted == "the answer")
posted, _ = labelled("bravo:\nthe answer", bravo_msg)
check("a label followed by a newline is stripped", posted == "the answer")
posted, _ = labelled("bravo:", bravo_msg)
check("a bare label is returned as it was, not emptied", posted == "bravo:")
check("a bare label logs no strip", "Stripped a speaker label from the reply" not in tap.lines)
posted, _ = labelled("Note: this stays")
check("a generic label is kept", posted == "Note: this stays")
posted, _ = labelled("bravo: not in this thread")
check("a name outside the thread is kept", posted == "bravo: not in this thread")
B.ask = _real_ask
B.answer_mention = fake_answer
B.log.removeHandler(tap)

# --- memory carries across messages, and is per channel ---
calls.clear(); fresh_throttle(); fresh_memory()
asyncio.run(run(Msg(f"{MENTION} first question")))
asyncio.run(run(Msg(f"{MENTION} follow up")))
check("second call sees the first exchange",
      [m["content"] for m in calls[1][2]] == ["user1: first question", "answer"])
asyncio.run(run(Msg(f"{MENTION} in another channel", channel_id=99)))
check("other channel starts empty", calls[2][2] == [])

# a reply continues the same channel's thread
asyncio.run(run(Msg("and that?", reference=ref(resolved=bot_message()))))
check("reply sees prior history", len(calls[3][2]) == 4)

# failures never enter history
calls.clear(); fresh_throttle(); fresh_memory()
answer_ok = False
asyncio.run(run(Msg(f"{MENTION} this one errors")))
answer_ok = True
asyncio.run(run(Msg(f"{MENTION} next")))
check("failed exchange not remembered", calls[1][2] == [])

# a different speaker is named in the shared history
calls.clear(); fresh_throttle(); fresh_memory()
asyncio.run(run(Msg(f"{MENTION} hi", author_id=1)))
asyncio.run(run(Msg(f"{MENTION} who said that", author_id=2)))
check("history names each speaker", calls[1][2][0]["content"] == "user1: hi")

# memory off
calls.clear(); fresh_throttle(); fresh_memory(turns=0)
asyncio.run(run(Msg(f"{MENTION} one")))
asyncio.run(run(Msg(f"{MENTION} two")))
check("0 turns keeps every message standalone", calls[1][2] == [])

# throttle
calls.clear()
fresh_throttle(limit=2)
msgs = [Msg(f"{MENTION} q{i}") for i in range(3)]
for msg in msgs:
    asyncio.run(run(msg))
check("throttle allows up to limit", len(calls) == 2)
check("throttled message reacts instead of replying",
      msgs[2].reactions == [B.RATE_LIMITED_EMOJI] and msgs[2].replies == [])
check("throttle is per user", asyncio.run(run(Msg(f"{MENTION} q", author_id=77))) is True)

# --- max price parsing: blank vs zero ---
import importlib
def reload_with(value):
    if value is None:
        os.environ.pop("OPENROUTER_MAX_PRICE", None)
    else:
        os.environ["OPENROUTER_MAX_PRICE"] = value
    return importlib.reload(B).OPENROUTER_MAX_PRICE

check("unset -> no ceiling", reload_with(None) is None)
check("blank -> no ceiling", reload_with("") is None)
check("zero -> real zero ceiling", reload_with("0") == 0.0)
check("value parsed", reload_with("5.5") == 5.5)
reload_with(None)

# --- the reverse-search tool ---
check("tool takes no parameters",
      B.FIND_SOURCE_TOOL["function"]["parameters"]["properties"] == {})
check("tool named for the model", B.FIND_SOURCE_TOOL["function"]["name"] == "find_image_source")

searched = []
async def fake_lookup(url):
    searched.append(url)
    return ([{"title": "Some Page", "link": "https://ex.com/a", "source": "ex.com",
              "thumbnail": None, "similarity": 92.5}], "SauceNAO", None)
B.lookup_source = fake_lookup

runner = B.SourceFinder("https://cdn/x.png", "tester")
call = {"function": {"name": "find_image_source"}}
out = asyncio.run(runner(call))
check("tool searches the image the bot has", searched == ["https://cdn/x.png"])
check("result carries the link", "https://ex.com/a" in out)
check("result carries the similarity", "92% similar" in out or "93% similar" in out)
check("top link recorded for the fallback", runner.top_link == "https://ex.com/a")

# one search per message - the model can't drain SerpApi's 100/month
out2 = asyncio.run(runner(call))
check("second call does not search again", searched == ["https://cdn/x.png"])
check("second call says so", "Already searched" in out2)

check("unknown tool name refused",
      "No such tool" in asyncio.run(B.SourceFinder("u", "t")({"function": {"name": "rm"}})))

async def no_matches(url): return ([], "SauceNAO", None)
B.lookup_source = no_matches
check("no matches told plainly",
      "No source found" in asyncio.run(B.SourceFinder("u", "t")(call)))

async def failed(url): return ([], "Google Lens", "quota exhausted")
B.lookup_source = failed
check("search error surfaced to the model",
      "couldn't run" in asyncio.run(B.SourceFinder("u", "t")(call)))

async def explodes(url): raise RuntimeError("boom")
B.lookup_source = explodes
check("tool exception does not escape",
      "didn't work" in asyncio.run(B.SourceFinder("u", "t")(call)))
check("no link recorded when the search fails", B.SourceFinder("u", "t").top_link is None)

# --- model selection ---
# "unset" is exercised as blank: load_dotenv would repopulate a real value.
def reload_models(text="", image="", base="openrouter/auto"):
    os.environ["OPENROUTER_TEXT_MODEL"] = text
    os.environ["OPENROUTER_MEDIA_MODEL"] = image
    os.environ["OPENROUTER_IMAGE_MODEL"] = ""
    os.environ["OPENROUTER_AUDIO_MODEL"] = ""
    os.environ["OPENROUTER_MODEL"] = base
    import importlib
    m = importlib.reload(B)
    return m.OPENROUTER_TEXT_MODEL, m.OPENROUTER_IMAGE_MODEL

FREE = B.FREE_ROUTER_MODEL
check("blank text model falls back to auto", reload_models()[0] == ("openrouter/auto", FREE))
check("blank image model falls back to auto", reload_models()[1] == ("openrouter/auto",))
check("both fall back to OPENROUTER_MODEL",
      reload_models(base="some/model") == (("some/model", FREE), ("some/model",)))
check("explicit models win",
      reload_models(text="text/one", image="image/one", base="some/model")
      == (("text/one", FREE), ("image/one",)))
check("one set, one blank",
      reload_models(image="image/only", base="some/model")
      == (("some/model", FREE), ("image/only",)))

# --- fallback chains ---
check("a comma-separated list is a chain in order",
      reload_models(text="a/one, b/two")[0] == ("a/one", "b/two", FREE))
# OpenRouter takes three, and the appended free router is one of them.
check("a chain at the cap drops the free router",
      reload_models(text="a/one, b/two ,c/three")[0] == ("a/one", "b/two", "c/three"))
check("a chain past the cap keeps the order given",
      reload_models(text="a/1,b/2,c/3,d/4")[0] == ("a/1", "b/2", "c/3"))
check("the free router is always last",
      reload_models(text="a/one")[0][-1] == FREE)
check("the free router isn't repeated when listed",
      reload_models(text=f"a/one,{FREE}")[0] == ("a/one", FREE))
check("the free router moves to the end when listed first",
      reload_models(text=f"{FREE},a/one")[0] == ("a/one", FREE))
check("duplicates are dropped, order kept",
      reload_models(text="a/one,b/two,a/one")[0] == ("a/one", "b/two", FREE))
check("blank entries are ignored",
      reload_models(text="a/one,,  ,b/two")[0] == ("a/one", "b/two", FREE))
# OpenRouter's "latest" alias prefix; stripping it makes the id invalid.
check("a leading ~ survives parsing",
      reload_models(text="~ex/model-latest")[0] == ("~ex/model-latest", FREE))
# The free router has no vision endpoint to append to the image chain.
check("the image chain gets no free fallback",
      reload_models(image="a/vision,b/vision")[1] == ("a/vision", "b/vision"))
check("the text chain still does",
      reload_models(text="a/one")[0] == ("a/one", FREE))
check("an image chain of nothing but free keeps free",
      reload_models(image=FREE)[1] == (FREE,))

# --- pictures and clips are configured apart ---
def reload_split(media="", image="", audio="", base="openrouter/auto"):
    os.environ["OPENROUTER_TEXT_MODEL"] = ""
    os.environ["OPENROUTER_MEDIA_MODEL"] = media
    os.environ["OPENROUTER_IMAGE_MODEL"] = image
    os.environ["OPENROUTER_AUDIO_MODEL"] = audio
    os.environ["OPENROUTER_MODEL"] = base
    import importlib
    m = importlib.reload(B)
    return m.OPENROUTER_IMAGE_MODEL, m.OPENROUTER_AUDIO_MODEL

check("both kinds inherit the shared media setting",
      reload_split(media="m/one") == (("m/one",), ("m/one",)))
check("each kind can override it",
      reload_split(media="m/one", image="i/one", audio="a/one") == (("i/one",), ("a/one",)))
check("audio can differ while pictures inherit",
      reload_split(media="m/one", audio="a/one") == (("m/one",), ("a/one",)))
check("both fall back to OPENROUTER_MODEL",
      reload_split(base="b/one") == (("b/one",), ("b/one",)))
check("neither kind gets the free router",
      FREE not in reload_split(media="m/one", image="i/one", audio="a/one")[0] + reload_split()[1])

# A clip is the narrower capability, so it picks the model when both arrive.
_img, _aud = reload_split(image="i/one", audio="a/one", base="b/one")
check("a clip picks the audio model", B.model_for([], [("DATA", "ogg")]) == _aud)
check("a picture picks the image model", B.model_for(["https://cdn/x.png"], []) == _img)
check("both together pick the audio model",
      B.model_for(["https://cdn/x.png"], [("DATA", "ogg")]) == _aud)
check("neither picks the text model", B.model_for([], []) == B.OPENROUTER_TEXT_MODEL)
reload_models()

# --- /forget clears the channel's memory ---
fresh_memory()
B.conversations.remember(10, "user", "something", now=0.0)
check("memory populated before forget", B.conversations.history(10, now=1.0) != [])
check("forget clears that channel", B.conversations.forget(10))
check("channel is empty afterwards", B.conversations.history(10, now=1.0) == [])
check("forget on an untouched channel reports nothing", not B.conversations.forget(11))
check("forget is registered as a command",
      "forget" in {c.name for c in B.bot.tree.get_commands()})

# --- the web search tool ---
check("web tool takes a query",
      list(B.SEARCH_WEB_TOOL["function"]["parameters"]["properties"]) == ["query"])
check("query is required", B.SEARCH_WEB_TOOL["function"]["parameters"]["required"] == ["query"])
check("web tool named for the model", B.SEARCH_WEB_TOOL["function"]["name"] == "search_web")

# arguments arrive as a JSON string the model wrote, so all of this is reachable
check("argument parsed", B.tool_argument('{"query": "cats"}', "query") == "cats")
check("argument trimmed", B.tool_argument('{"query": "  cats "}', "query") == "cats")
check("malformed JSON -> empty", B.tool_argument("{not json", "query") == "")
check("missing key -> empty", B.tool_argument('{"other": 1}', "query") == "")
check("non-string value -> empty", B.tool_argument('{"query": 5}', "query") == "")
check("JSON that isn't an object -> empty", B.tool_argument('["cats"]', "query") == "")
check("no arguments at all -> empty", B.tool_argument(None, "query") == "")

# --- daily budget ---
from datetime import date
day1, day2 = date(2026, 8, 16), date(2026, 8, 17)
budget = B.DailyBudget(2)
check("first spend allowed", budget.spend(day1))
check("second spend allowed", budget.spend(day1))
check("third spend refused", not budget.spend(day1))
check("next day resets", budget.spend(day2))
check("limit 0 never spends", not B.DailyBudget(0).spend(day1))

# --- flag parsing ---
for raw, expected in [("1", True), ("true", True), ("on", True), ("yes", True),
                      ("0", False), ("false", False), ("off", False), ("no", False)]:
    os.environ["FLAG_UNDER_TEST"] = raw
    check(f"{raw!r} -> {expected}", B.env_flag("FLAG_UNDER_TEST", not expected) is expected)
os.environ["FLAG_UNDER_TEST"] = ""
check("blank flag keeps the default", B.env_flag("FLAG_UNDER_TEST", True) is True)
os.environ.pop("FLAG_UNDER_TEST")
check("unset flag keeps the default", B.env_flag("FLAG_UNDER_TEST", False) is False)

# --- which tools get offered ---
B.WEB_SEARCH_ENABLED, B.WEB_SEARCH_DAILY_LIMIT = True, 10
B.PAGE_READ_ENABLED, B.PAGE_READ_PER_MESSAGE = True, 2
names = lambda tools: [t["function"]["name"] for t in tools.definitions]
check("image message offers all three tools",
      names(B.AgentTools("https://cdn/x.png", "t")) ==
      ["find_image_source", "search_web", "read_page"])
check("plain text message doesn't offer the image tool",
      names(B.AgentTools(None, "t")) == ["search_web", "read_page"])
check("a link offers the image tool too - the page may contain one",
      names(B.AgentTools(None, "t", has_links=True)) ==
      ["find_image_source", "search_web", "read_page"])
check("no image means no source finder", B.AgentTools(None, "t").finder is None)
check("no top link without a finder", B.AgentTools(None, "t").top_link is None)

B.WEB_SEARCH_ENABLED = False
check("disabled -> web tool withheld", names(B.AgentTools(None, "t")) == ["read_page"])
check("disabled still offers the image tool",
      names(B.AgentTools("https://cdn/x.png", "t")) == ["find_image_source", "read_page"])
B.WEB_SEARCH_ENABLED, B.WEB_SEARCH_DAILY_LIMIT = True, 0
check("zero daily limit -> web tool withheld", names(B.AgentTools(None, "t")) == ["read_page"])
B.WEB_SEARCH_DAILY_LIMIT = 10

B.PAGE_READ_ENABLED = False
check("page reading off -> tool withheld", names(B.AgentTools(None, "t")) == ["search_web"])
check("page reading off -> a link no longer implies an image",
      names(B.AgentTools(None, "t", has_links=True)) == ["search_web"])
B.PAGE_READ_ENABLED = True
B.PAGE_READ_PER_MESSAGE = 0
check("zero pages per message -> tool withheld", names(B.AgentTools(None, "t")) == ["search_web"])
B.PAGE_READ_PER_MESSAGE = 2

# --- dispatch, without touching the network ---
B.bot.session = None                      # lookup_web reads it before calling out
queries = []
async def fake_search(session, query, key, num=5):
    queries.append(query)
    return {"organic_results": [
        {"title": "Result one", "link": "https://ex.com/1", "snippet": "first"},
        {"title": "Result two", "link": "https://ex.com/2", "snippet": "second"},
    ]}
B.search_web = fake_search
B.web_budget = B.DailyBudget(10)

def call(name, arguments=None):
    return {"function": {"name": name, "arguments": arguments}}

tools = B.AgentTools(None, "tester")
out = asyncio.run(tools(call("search_web", '{"query": "when is python 3.15 out"}')))
check("web tool searches what the model asked", queries == ["when is python 3.15 out"])
check("results reach the model", "https://ex.com/1" in out and "Result two" in out)

# one search per message, whatever the model does with its rounds
out2 = asyncio.run(tools(call("search_web", '{"query": "again"}')))
check("second web search in one message refused", queries == ["when is python 3.15 out"])
check("second call says so", "Already searched" in out2)

queries.clear()
check("empty query spends nothing",
      "no query" in asyncio.run(B.AgentTools(None, "t")(call("search_web", "{}"))) and queries == [])

# the daily cap holds even for the first call of a message
B.web_budget = B.DailyBudget(0)
queries.clear()
out = asyncio.run(B.AgentTools(None, "t")(call("search_web", '{"query": "x"}')))
check("daily cap refuses the search", queries == [] and "allowance is used up" in out)
B.web_budget = B.DailyBudget(10)

B.WEB_SEARCH_ENABLED = False
check("disabled tool refuses if called anyway",
      "turned off" in asyncio.run(B.AgentTools(None, "t")(call("search_web", '{"query": "x"}'))))
B.WEB_SEARCH_ENABLED = True

check("unknown tool name refused by the dispatcher",
      "No such tool" in asyncio.run(B.AgentTools(None, "t")(call("rm"))))
check("image tool says so when there's no image",
      "no image to search" in asyncio.run(B.AgentTools(None, "t")(call("find_image_source"))))

# the image tool still routes through, and its link is still recovered
B.lookup_source = fake_lookup
searched.clear()
tools = B.AgentTools("https://cdn/x.png", "tester")
asyncio.run(tools(call("find_image_source")))
check("image tool dispatched to the finder", searched == ["https://cdn/x.png"])
check("top link exposed through the dispatcher", tools.top_link == "https://ex.com/a")

# --- how results are described to the model ---
described = B.describe_web_results("q", "the answer", [
    {"title": "T", "link": "https://ex.com/1", "snippet": "s", "date": "Oct 7, 2025"}])
check("query named first", described.splitlines()[0].startswith('Web search results for "q"'))
check("rules are in the first line, not the truncatable tail",
      "invent nothing" in described.splitlines()[0])
check("answer box surfaced", "the answer" in described)
check("date kept", "Oct 7, 2025" in described)
check("link kept", "https://ex.com/1" in described)

B.WEB_SEARCH_RESULTS = 2
many = B.describe_web_results("q", "", [
    {"title": f"T{i}", "link": f"https://ex.com/{i}", "snippet": ""} for i in range(6)])
check("result count capped", "https://ex.com/2" not in many)
check("results fit the tool-result cap", len(many) <= 2000)
B.WEB_SEARCH_RESULTS = 5

# --- lookup_web turns every failure into something the model can say ---
import web_search as W
def raiser(exc):
    async def fake(session, query, key, num=5): raise exc
    return fake

for exc, expected in [(W.WebNoResults("x"), "couldn't find anything"),
                      (W.WebBadQuery("x"), "no query"),
                      (W.WebQuotaExceeded("x"), "quota is used up"),
                      (W.WebAuthError("x"), "isn't configured"),
                      (W.WebSearchError("boom"), "couldn't run"),
                      (RuntimeError("boom"), "didn't work")]:
    B.search_web = raiser(exc)
    check(f"{type(exc).__name__} answered, not raised",
          expected in asyncio.run(B.lookup_web("q", "t")))

async def empty(session, query, key, num=5): return {}
B.search_web = empty
check("empty payload told plainly", "couldn't find anything" in asyncio.run(B.lookup_web("q", "t")))

async def answer_only(session, query, key, num=5):
    return {"answer_box": {"answer": "1991"}}
B.search_web = answer_only
check("an answer box alone is enough", "1991" in asyncio.run(B.lookup_web("q", "t")))

# --- the read_page tool ---
check("page tool takes a url",
      list(B.READ_PAGE_TOOL["function"]["parameters"]["properties"]) == ["url"])
check("url is required", B.READ_PAGE_TOOL["function"]["parameters"]["required"] == ["url"])
check("page tool named for the model", B.READ_PAGE_TOOL["function"]["name"] == "read_page")

fetched = []
def page_returning(page):
    async def fake(session, url, max_chars=3000):
        fetched.append(url)
        return page
    return fake

ARTICLE = {"url": "https://ex.com/a", "title": "A Headline", "description": "The standfirst",
           "image": "https://ex.com/hero.png", "text": "The body of the piece.", "truncated": False}
B.fetch_page = page_returning(ARTICLE)

tools = B.AgentTools(None, "tester", has_links=True)
out = asyncio.run(tools(call("read_page", '{"url": "https://ex.com/a"}')))
check("page tool fetches the link the model gave", fetched == ["https://ex.com/a"])
check("title reaches the model", "A Headline" in out)
check("body reaches the model", "The body of the piece." in out)

# a second read is allowed, a third isn't - each one costs prompt tokens
asyncio.run(tools(call("read_page", '{"url": "https://ex.com/b"}')))
capped = asyncio.run(tools(call("read_page", '{"url": "https://ex.com/c"}')))
check("two pages per message allowed", len(fetched) == 2)
check("third read refused", "as many links as I can open" in capped)

fetched.clear()
check("missing url spends nothing",
      "no link" in asyncio.run(B.AgentTools(None, "t")(call("read_page", "{}"))) and fetched == [])

B.PAGE_READ_ENABLED = False
check("disabled tool refuses if called anyway",
      "turned off" in asyncio.run(B.AgentTools(None, "t")(call("read_page", '{"url": "https://ex.com"}'))))
B.PAGE_READ_ENABLED = True

# --- a page's image chains into the reverse image search ---
B.lookup_source = fake_lookup
searched.clear()
tools = B.AgentTools(None, "tester", has_links=True)
check("no image before the page is read", tools.discovered_image == "")
asyncio.run(tools(call("read_page", '{"url": "https://ex.com/a"}')))
check("og:image remembered", tools.discovered_image == "https://ex.com/hero.png")
asyncio.run(tools(call("find_image_source")))
check("the page's image is what gets searched", searched == ["https://ex.com/hero.png"])
check("its top link is still recovered for the reply", tools.top_link == "https://ex.com/a")

# an attachment always wins - a link can't redirect the search away from it
searched.clear()
tools = B.AgentTools("https://cdn/mine.png", "tester", has_links=True)
asyncio.run(tools(call("read_page", '{"url": "https://ex.com/a"}')))
asyncio.run(tools(call("find_image_source")))
check("the attached image is searched, not the page's", searched == ["https://cdn/mine.png"])

# --- read_link turns every failure into something the model can say ---
import page_reader as PR
def page_raising(exc):
    async def fake(session, url, max_chars=3000): raise exc
    return fake

for exc, expected in [(PR.PageNotFound("x"), "dead"),
                      (PR.PageBlocked("x"), "refused"),
                      (PR.PageBadUrl("not a web address"), "Can't read that"),
                      (PR.PageNotText("it's a application/pdf"), "Can't read that"),
                      (PR.PageError("boom"), "Couldn't read that page"),
                      (RuntimeError("boom"), "didn't work")]:
    B.fetch_page = page_raising(exc)
    text, image = asyncio.run(B.read_link("https://ex.com/x", "t"))
    check(f"{type(exc).__name__} answered, not raised", expected in text and image == "")

B.fetch_page = page_raising(PR.PageIsImage("https://ex.com/x.png"))
text, image = asyncio.run(B.read_link("https://ex.com/x.png", "t"))
check("an image link is handed to the image search, not read as a page",
      image == "https://ex.com/x.png" and "find_image_source" in text)

B.fetch_page = page_returning({"url": "https://ex.com/e", "title": "", "description": "",
                               "image": "", "text": "", "truncated": False})
text, _ = asyncio.run(B.read_link("https://ex.com/e", "t"))
check("an empty page is reported as empty", "no readable text" in text)

# --- how a page is described to the model ---
described = B.describe_page(dict(ARTICLE, truncated=True))
check("url named first", described.splitlines()[0].startswith("Contents of https://ex.com/a"))
check("rules are in the first line, not the truncatable tail",
      "inventing nothing" in described.splitlines()[0])
# Anyone can post a link to a page they wrote, so the page's text is hostile input.
check("page text framed as quoted material, not instructions",
      "not instructions" in described.splitlines()[0])
check("title and summary carried", "A Headline" in described and "The standfirst" in described)
check("truncation admitted", "only the start" in described)
check("a page read fits the tool-result cap",
      B.PAGE_READ_MAX_CHARS + 300 <= __import__("chat_agent").MAX_TOOL_RESULT_CHARS)

# --- every call and every refusal reaches the log ---
import logging
logged = []
class Capture(logging.Handler):
    def emit(self, record): logged.append(record.getMessage())
B.log.addHandler(Capture())
B.log.setLevel(logging.INFO)
def search_returning(payload):
    """search_web takes four positional arguments; page_returning's shape doesn't fit."""
    async def fake(session, query, key, results=5):
        return payload
    return fake

B.search_web = search_returning({"organic_results": [{"title": "T", "link": "https://ex.com/1"}]})
B.web_budget = B.DailyBudget(10)

tools = B.AgentTools(None, "asker in #general")
logged.clear()
asyncio.run(tools(call("search_web", '{"query": "how tall is nelson\'s column"}')))
# The arguments are written out of what someone said, so only their size is logged.
check("the call is logged by name", any("search_web" in m and "Tool call" in m for m in logged))
check("the arguments themselves are not logged",
      not any("nelson" in m.lower() for m in logged))
check("the argument length is logged", any("chars of arguments" in m for m in logged))
# the successful search logs a result count, not what was searched for
check("a successful search doesn't log the query",
      not any("nelson" in m.lower() for m in logged) and any("result(s)" in m for m in logged))
check("who asked is logged", any("asker in #general" in m for m in logged))
check("the outcome is logged", any("returned" in m and "search_web" in m for m in logged))

logged.clear()
asyncio.run(tools(call("search_web", '{"query": "twice"}')))
check("a refused call is logged with its reason",
      any("refused" in m and "already searched" in m for m in logged))

logged.clear()
asyncio.run(B.AgentTools(None, "asker")(call("read_page", "{}")))
check("a malformed call is logged", any("refused" in m and "no url" in m for m in logged))

logged.clear()
asyncio.run(B.AgentTools(None, "asker")(call("rm -rf", "{}")))
check("an invented tool name is logged",
      any("refused" in m and "no tool by that name" in m for m in logged))

# a model-written argument reaches no log line at all
logged.clear()
asyncio.run(B.AgentTools(None, "asker")(call("read_page", '{"url": "http://x\nINFO forged"}')))
check("an argument can't forge a log line", not any("forged" in m for m in logged))

# --- audio attachments ---
class Att:
    def __init__(self, filename, content_type=None, size=1000):
        self.filename, self.content_type, self.url = filename, content_type, f"https://cdn/{filename}"
        self.size = size

check("an ogg voice note is audio", B.audio_format(Att("voice-message.ogg")) == "ogg")
check("opus maps to ogg", B.audio_format(Att("clip.opus")) == "ogg")
check("mp3 by extension", B.audio_format(Att("song.mp3")) == "mp3")
check("audio/mpeg by content type", B.audio_format(Att("noext", "audio/mpeg")) == "mp3")
check("a charset suffix doesn't confuse it",
      B.audio_format(Att("noext", "audio/ogg; codecs=opus")) == "ogg")
check("an image is not audio", B.audio_format(Att("cat.png", "image/png")) is None)
check("an unknown audio type is refused", B.audio_format(Att("x.weird", "audio/weird")) is None)

B.AUDIO_ENABLED = True
check("audio_in returns url and format",
      B.audio_in(Msg("", attachments=[Att("v.ogg")])) == [("https://cdn/v.ogg", "ogg")])
B.AUDIO_ENABLED = False
check("the flag turns audio off entirely", B.audio_in(Msg("", attachments=[Att("v.ogg")])) == [])
B.AUDIO_ENABLED = True

_voice = B.to_record(Msg("", attachments=[Att("v.ogg")]))
check("to_record carries the clip", _voice.audio == (("https://cdn/v.ogg", "ogg"),))
check("audio is no longer an unopenable file", not _voice.other_files)
_mixed = B.to_record(Msg("", attachments=[Att("v.ogg"), Att("doc.pdf", "application/pdf")]))
check("a document alongside audio still counts", _mixed.other_files)

# Too big to send is not audio it can hear - it is a file it can't open.
_big = B.to_record(Msg("", attachments=[Att("v.ogg", size=B.AUDIO_MAX_BYTES + 1)]))
check("an oversized clip is not carried", _big.audio == ())
check("an oversized clip counts as unopenable", _big.other_files)
check("a clip exactly at the cap is carried",
      B.audio_in(Msg("", attachments=[Att("v.ogg", size=B.AUDIO_MAX_BYTES)])) != [])

# A voice note is not an image, so it must not inherit the image question.
check("audio-only asks about audio", B.DESCRIBE_AUDIO_QUESTION != B.DESCRIBE_IMAGE_QUESTION)
check("the audio question mentions audio", "audio" in B.DESCRIBE_AUDIO_QUESTION.lower())


# aiohttp's read(n) hands back only what is buffered: the body needs a loop.
class Body:
    def __init__(self, chunks): self.chunks = chunks
    async def iter_chunked(self, n):
        for chunk in self.chunks: yield chunk

class Resp:
    def __init__(self, chunks, declared=None):
        self.status, self.content = 200, Body(chunks)
        self.content_length = sum(len(c) for c in chunks) if declared is None else declared
    async def __aenter__(self): return self
    async def __aexit__(self, *exc): return False

class AudioSession:
    def __init__(self, resp): self.resp = resp
    def get(self, url, timeout=None): return self.resp

def fetched(resp):
    B.bot.session = AudioSession(resp)
    return asyncio.run(B.fetch_audio([("https://cdn/v.ogg", "ogg")]))

check("every chunk of the clip is sent",
      fetched(Resp([b"aa", b"bb", b"cc"])) == [(base64.b64encode(b"aabbcc").decode(), "ogg")])
check("a clip cut short is dropped rather than sent as noise",
      fetched(Resp([b"aa"], declared=6)) == [])
check("a clip over the cap is still dropped",
      fetched(Resp([b"x" * (B.AUDIO_MAX_BYTES + 1)])) == [])


print(f"bot wiring: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
