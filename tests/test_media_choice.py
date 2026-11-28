"""Making a picture, a video or a song when the request names no model ("Automatic"), and the song's own
parts: which engine is chosen and why, which video workflows need a starting picture, what the songwriter
hands the music model, and how a finished song is levelled. No model or engine is called."""
import asyncio
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


# ── which model ──────────────────────────────────────────────────────────────

@pytest.fixture
def choice(monkeypatch):
    from src import media_choice
    state = {"settings": {}, "images": ["comfy-flux2-dev", "comfy-flux2-klein", "comfy-z-image-turbo"], "up": True}
    monkeypatch.setattr(media_choice, "_setting", lambda key, owner: state["settings"].get(key, ""))

    async def images():
        return list(state["images"]) if state["up"] else []
    monkeypatch.setattr(media_choice, "comfy_image_models", images)
    return media_choice, state


def test_a_picture_goes_to_the_quickest_good_comfyui_model_unless_the_person_chose(choice):
    media_choice, state = choice
    pick = lambda: asyncio.run(media_choice.image_model("sam"))
    assert pick() == "comfy-z-image-turbo"                      # not the first in the catalogue, not the 32B showpiece
    state["images"] = ["comfy-flux2-dev", "comfy-flux2-klein"]
    assert pick() == "comfy-flux2-klein"
    state["images"] = ["comfy-noobai-xl"]
    assert pick() == "comfy-noobai-xl"                          # nothing from the list: whatever ComfyUI has
    # The person's own choice wins when it can run...
    state["images"] = ["comfy-flux2-dev", "comfy-flux2-klein", "comfy-z-image-turbo"]
    state["settings"]["image_model"] = "comfy-flux2-klein"
    assert pick() == "comfy-flux2-klein"
    # ...a model-server model is passed on as it is (that path resolves it)...
    state["settings"]["image_model"] = "qwen-image"
    assert pick() == "qwen-image"
    # ...and a ComfyUI choice that cannot run right now gives way instead of failing the picture
    state["settings"]["image_model"] = "comfy-krea2-turbo"
    assert pick() == "comfy-z-image-turbo"
    # ComfyUI down and nothing chosen: "" leaves it to the model server's own detection
    state["up"], state["settings"] = False, {}
    assert pick() == ""


def test_a_video_honours_a_comfyui_setting_and_prefers_comfyui_otherwise(choice):
    media_choice, state = choice
    swap, comfy = ["wan2.2-t2v"], ["comfy-wan2.2-t2v", "comfy-hunyuanvideo1.5-t2v", "comfy-ltx2-19b-fast"]
    # The bug this replaced: a ComfyUI workflow named in the setting was "not served" whenever the model
    # server also had a video model, and every video went to that one
    state["settings"]["video_model"] = "comfy-wan2.2-t2v"
    assert media_choice.video_model("sam", swap, comfy) == "comfy-wan2.2-t2v"
    state["settings"]["video_model"] = "wan2.2-t2v"
    assert media_choice.video_model("sam", swap, comfy) == "wan2.2-t2v"            # a model-server model, if that is the choice
    # Nothing chosen: ComfyUI before the model server (its jobs queue; the model server's push each other out)
    state["settings"] = {}
    assert media_choice.video_model("sam", swap, comfy) == "comfy-ltx2-19b-fast"
    assert media_choice.video_model("sam", swap, ["comfy-hunyuanvideo1.5-t2v"]) == "comfy-hunyuanvideo1.5-t2v"
    assert media_choice.video_model("sam", swap, []) == "wan2.2-t2v"
    assert media_choice.video_model("sam", [], []) == ""
    # Animating a still: the setting names a text-to-video model, which is not among those that can do the job
    state["settings"]["video_model"] = "comfy-wan2.2-t2v"
    assert media_choice.video_model("sam", [], ["comfy-wan2.2-i2v", "comfy-hunyuanvideo1.5-i2v"], from_image=True) == "comfy-wan2.2-i2v"


def test_what_a_video_workflow_starts_from_is_a_fact_about_its_graph():
    from routes import video_routes
    from src import comfyui_workflows
    needs = {m: comfyui_workflows.video_needs_image(m) for m in comfyui_workflows.COMFY_VIDEO_MODELS}
    assert needs == {"comfy-wan2.2-t2v": False, "comfy-wan2.2-i2v": True, "comfy-hunyuanvideo1.5-t2v": False,
                     "comfy-hunyuanvideo1.5-i2v": True, "comfy-ltx2-19b-fast": False, "comfy-ltx2-19b-fast-nsfw": False}
    # The LTX-2 graphs are text-to-video: by name they were called image-to-video, and could be started neither way
    assert video_routes._is_i2v("comfy-ltx2-19b-fast") is False and video_routes._needs_image("comfy-ltx2-19b-fast") is False
    assert video_routes._is_i2v("comfy-wan2.2-i2v") is True and video_routes._needs_image("comfy-wan2.2-i2v") is True
    assert video_routes._needs_image("wan2.2-t2v") is False                       # a model-server pipeline never needs one
    served = _read("routes/video_routes.py")
    assert "swap = video_generation.list_video_models(user)\n            comfy = await _comfy_models()" in served
    assert 'm["t2v"] = not _needs_image(' in served


def test_every_way_of_asking_for_a_picture_can_reach_comfyui(monkeypatch):
    # A picture asked for in chat (do_generate_image) goes to ComfyUI when "Automatic" lands there...
    import src.ai_interaction as ai
    import src.settings as st
    from src import comfy_images, media_choice
    asked = {}

    async def ready():
        return ["comfy-flux2-klein", "comfy-z-image-turbo"]

    async def render(model, prompt, **kw):
        asked.update(model=model, prompt=prompt, **kw)
        return {"results": "ok", "image_url": "/api/generated-image/x.png", "image_model": model, "image_size": kw.get("size")}

    monkeypatch.setattr(st, "load_settings", lambda: {})
    monkeypatch.setattr(media_choice, "comfy_image_models", ready)
    monkeypatch.setattr(media_choice, "_setting", lambda key, owner: "")
    monkeypatch.setattr(comfy_images, "generate", render)
    out = asyncio.run(ai.do_generate_image("a red fox asleep in the snow", owner="sam"))
    assert out["image_model"] == "comfy-z-image-turbo" and asked["size"] == "1024x1024" and asked["owner"] == "sam"
    # ...a model named on the request's second line wins, and a model-server model still goes the old way
    out = asyncio.run(ai.do_generate_image("a red fox\ncomfy-flux2-klein", owner="sam"))
    assert out["image_model"] == "comfy-flux2-klein"
    route = _read("routes/image_gen_routes.py")
    assert "model = await media_choice.image_model(user)" in route and "comfy_images.generate(" in route
    # "Improve my description" writes on the CPU model while a render holds the GPU
    assert "gpu_guard.busy_swap(model, url, owner=user or None)" in route
    assert comfy_images._dims("1344x768") == (1344, 768) and comfy_images._dims("") == (1024, 1024) and comfy_images._dims("9999x10") == (2048, 256)
    # A picture too large for the engine's memory is scaled down in its own proportions, never attempted
    assert comfy_images._dims("1280x1280") == (1280, 1280) and comfy_images._dims("1536x864") == (1536, 864)
    for wanted in ("1536x1536", "2048x2048", "1920x1088", "2048x1024"):
        w, h = comfy_images._dims(wanted)
        aw, ah = (int(x) for x in wanted.split("x"))
        assert w * h <= comfy_images.MAX_PIXELS and w % 16 == 0 and h % 16 == 0 and abs(w / h - aw / ah) < 0.05, wanted


# ── the song ─────────────────────────────────────────────────────────────────

def test_the_songwriters_parts_are_checked_against_what_the_music_model_takes():
    from services import songwriter as sw
    reply = {
        "title": "Sock Thief", "instrumental": False, "bpm": 176, "key": "E major", "time": "4/4", "language": "en",
        "style": "fast raw punk rock, distorted power chords, pounding drums, shouted male vocal, 176 BPM, garage recording",
        "lyrics": "Verse 1:\nMy dog runs off with my socks again\nHe hides them under the bed\n\n**Chorus**\nSOCK THIEF, sock thief\nGive them back to me\n\n[guitar solo]\n\n(Chorus)\nSOCK THIEF, sock thief\nGive them back to me",
    }
    song = sw.settle(reply, "punk rock song about my dog who steals socks")
    assert song["title"] == "Sock Thief" and song["bpm"] == 176 and song["keyscale"] == "E major" and song["timesignature"] == "4"
    assert "BPM" not in song["tags"] and song["tags"].startswith("fast raw punk rock")      # tempo has its own field
    assert song["instrumental"] is False and song["written"] is True
    assert song["lyrics"].split("\n")[0] == "[Verse 1]" and "\n\n[Chorus]\nSOCK THIEF, sock thief" in song["lyrics"]
    assert "\n\n[Guitar Solo]\n\n[Chorus]\n" in song["lyrics"] and "**" not in song["lyrics"]
    # Values the music model does not take are replaced from the style, never passed on
    odd = sw.settle({"style": "slow country ballad, pedal steel, warm female vocal", "lyrics": "[Verse 1]\nThe porch light hums a tune tonight\nAnd I am waiting here",
                     "bpm": 900, "key": "H minor", "time": "5/4"}, "a slow country ballad")
    assert odd["bpm"] == 70 and odd["keyscale"] == "G major" and odd["timesignature"] == "4"
    assert sw.key_of("Am") == "A minor" and sw.key_of("f# minor") == "F# minor" and sw.key_of("Bb") == "Bb major" and sw.key_of("C Major") == "C major"
    assert sw.key_of("H") == "" and sw.time_of("3/4") == "3" and sw.time_of("6/8") == "6" and sw.time_of("7") == ""
    from src import comfyui_workflows
    for words, bpm, key in sw.STYLES:
        assert key in comfyui_workflows.ACE_KEYSCALES and 40 <= bpm <= 220, words
    assert set(sw.TIMES) == set(comfyui_workflows.ACE_TIME_SIGNATURES)


def test_a_direction_in_brackets_is_not_left_to_be_sung():
    from services import songwriter as sw
    reply = {"style": "soft lullaby, warm female vocal, fingerpicked guitar",
             "lyrics": "[Chorus]\nSLEEP, dear dragon, close your eyes\n(whispered) moonlight in the skies\nDream away (dream away)\n(x2)\n(softly) Peaceful fire will calmly hide"}
    words = sw.settle(reply, "a lullaby about a sleepy dragon")["lyrics"]
    assert "(whispered)" not in words and "(softly)" not in words and "(x2)" not in words
    assert "moonlight in the skies" in words and "Dream away (dream away)" in words       # sung backing words stay
    # A person's own lyrics are theirs: nothing is taken out
    own = "[Verse 1]\n(softly) Hush now, the day is done"
    assert sw.settle({}, "a lullaby", lyrics=own)["lyrics"] == own


def test_what_the_person_gave_is_kept():
    from services import songwriter as sw
    own = "Down by the river where the willows grow\nI lost my heart a long time ago\n\nCome back, come back to me"
    song = sw.settle({"style": "gentle folk, fingerpicked guitar, soft male vocal", "lyrics": "[Verse 1]\nSomething else entirely", "bpm": 92, "key": "D major"},
                     "a folk song", lyrics=own, bpm=84, keyscale="Em")
    assert "Down by the river where the willows grow" in song["lyrics"] and "Something else" not in song["lyrics"]
    assert song["lyrics"].startswith("[Verse 1]\nDown by the river") and "\n\n[Verse 2]\nCome back" in song["lyrics"]
    assert song["bpm"] == 84 and song["keyscale"] == "E minor"                    # theirs, not the model's
    tagged = "[Chorus]\nCome back, come back to me"
    assert sw.settle({}, "a folk song", lyrics=tagged)["lyrics"] == tagged       # already in sections: untouched
    # No singing, asked for in words or with the switch
    for song in (sw.settle({"style": "calm lo-fi beat, soft keys, vinyl crackle", "lyrics": "[Verse 1]\nla la la la la la la la la"}, "lofi beat to study to, no vocals"),
                 sw.settle({"style": "calm lo-fi beat, soft keys", "lyrics": "[Verse 1]\nla la la la la la la la la"}, "lofi beat", instrumental=True)):
        assert song["lyrics"] == "[Instrumental]" and song["instrumental"] is True
    # ...and their own words are sung even if the switch says otherwise
    assert sw.settle({}, "a folk song", lyrics=tagged, instrumental=True)["instrumental"] is False


def test_a_song_is_made_even_with_no_chat_model(monkeypatch):
    from services import songwriter as sw
    plain = sw.fallback("Punk rock song")
    assert plain["bpm"] == 172 and plain["keyscale"] == "E major" and plain["lyrics"] == "[Instrumental]" and plain["written"] is False
    assert sw.fallback("a waltz for my grandmother")["timesignature"] == "3" and sw.fallback("something nice")["bpm"] == 110
    assert sw.style_of("deep house track")[0] == 124 and sw.style_of("hip-hop about pizza")[0] == 90 and sw.style_of("xylophone") is None
    # A reply that is not JSON, or has nothing to sing, falls back without failing
    assert sw.settle(None, "Punk rock song")["bpm"] == 172
    thin = sw.settle({"style": "punk", "lyrics": "[Verse 1]\nla"}, "Punk rock song")
    assert thin["lyrics"] == "[Instrumental]" and thin["tags"] == "Punk rock song"
    # The chat model failing is not the song failing
    from src import endpoint_resolver, llm_core

    async def down(*a, **k):
        raise RuntimeError("engine down")
    monkeypatch.setattr(endpoint_resolver, "resolve_endpoint", lambda *a, **k: ("http://127.0.0.1:1/v1/chat/completions", "m", None))
    monkeypatch.setattr(llm_core, "llm_call_async", down)
    song = asyncio.run(sw.write("sam", "Punk rock song", seconds=60))
    assert song["written"] is False and song["bpm"] == 172

    async def answers(url, model, messages, **k):
        asked = messages[1]["content"]
        assert "about 14 sung lines" in asked and "punk rock song about my dog" in asked
        assert "seconds" not in asked and "minute" not in asked           # the size is lines, never a length of time
        return '```json\n{"title": "Good Boy", "style": "fast raw punk rock, power chords, shouted male vocal", "instrumental": false, "bpm": 180, "key": "A major", "time": "4", "language": "en", "lyrics": "[Verse 1]\\nHe ate my shoes and he ate my hat\\nHe chased the mailman and the cat\\n\\n[Chorus]\\nGOOD BOY, bad day\\nI love him anyway"}\n```'
    monkeypatch.setattr(llm_core, "llm_call_async", answers)
    song = asyncio.run(sw.write("sam", "punk rock song about my dog", seconds=60))
    assert song["written"] is True and song["title"] == "Good Boy" and song["bpm"] == 180 and song["keyscale"] == "A major"
    assert song["lyrics"].startswith("[Verse 1]\nHe ate my shoes") and "[Chorus]\nGOOD BOY, bad day" in song["lyrics"]
    # About one sung line every four seconds at a middling tempo, fewer when slow, more when fast
    assert sw._lines_for(30) == 6 and sw._lines_for(60) == 14 and sw._lines_for(180) == 46
    assert sw._lines_for(60, bpm=70) == 12 and sw._lines_for(60, bpm=180) == 17


def test_the_song_graph_carries_the_songs_own_tempo_and_key_and_keeps_headroom():
    from src import comfyui_workflows
    graph = comfyui_workflows.acestep15_song_graph("fast raw punk rock", lyrics="[Verse 1]\nhello there", seconds=60, seed=7,
                                                   bpm=176, keyscale="E major", timesignature="4")
    encode = next(n["inputs"] for n in graph.values() if n["class_type"] == "TextEncodeAceStepAudio1.5")
    assert (encode["bpm"], encode["keyscale"], encode["timesignature"], encode["duration"]) == (176, "E major", "4", 60.0)
    # A value the node would refuse never reaches it
    safe = comfyui_workflows.acestep15_song_graph("x", keyscale="H dorian", timesignature="5")
    encode = next(n["inputs"] for n in safe.values() if n["class_type"] == "TextEncodeAceStepAudio1.5")
    assert encode["keyscale"] == "C major" and encode["timesignature"] == "4"
    # Lossless out with headroom: the level is set once, afterwards
    kinds = [n["class_type"] for n in graph.values()]
    assert "SaveAudio" in kinds and "SaveAudioMP3" not in kinds
    volume = next(n["inputs"] for n in graph.values() if n["class_type"] == "AudioAdjustVolume")
    assert volume["volume"] == -6
    save = next(n["inputs"] for n in graph.values() if n["class_type"] == "SaveAudio")
    assert graph[save["audio"][0]]["class_type"] == "AudioAdjustVolume"


def test_a_song_is_brought_to_a_listening_level_without_clipping():
    from src import audio_finish
    assert audio_finish.gain_for(-20.0, -6.0) == pytest.approx(5.0)       # limited by the peak: -6 dBTP can only rise 5 dB to -1
    assert audio_finish.gain_for(-24.0, -12.0) == pytest.approx(10.0)     # room to reach -14 LUFS
    assert audio_finish.gain_for(-9.0, -0.5) == pytest.approx(-5.0)       # too loud: turned down to -14 LUFS
    assert audio_finish.gain_for(-60.0, -50.0) == audio_finish.MAX_GAIN_DB
    # Nothing to work with: handed back as it came, never an error
    assert audio_finish.finish(b"", "flac") == (b"", "flac")
    assert audio_finish.finish(b"not audio at all", "flac") == (b"not audio at all", "flac")


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="ffmpeg not on PATH")
def test_levelling_a_real_file(tmp_path):
    import subprocess
    from src import audio_finish
    quiet = tmp_path / "quiet.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4:sample_rate=48000", "-af", "volume=-8dB", "-ac", "2", str(quiet)], check=True)
    before = audio_finish.measure(str(quiet))
    assert before and before[0] < -25
    out, ext = audio_finish.finish(quiet.read_bytes(), "flac")
    assert ext == "mp3" and out[:3] in (b"ID3", b"\xff\xfb\x90", b"\xff\xfb\xb0") or out[:2] == b"\xff\xfb"
    done = tmp_path / "done.mp3"
    done.write_bytes(out)
    after = audio_finish.measure(str(done))
    assert after and abs(after[0] - audio_finish.TARGET_LUFS) < 1.5 and after[1] <= audio_finish.CEILING_DBTP + 0.6


def test_the_create_screen_asks_for_a_song_in_plain_words():
    page = _read("static/js/studioHome.js")
    assert "if (draft.instrumental && !body.lyrics) body.instrumental = true;" in page
    assert "Leave empty and the words are written for you." in page and "'Writing the song'" in page
    assert "options.models.video.filter((m) => m.t2v !== false)" in page
    assert "[1024, 1024], [1280, 1280]" in page and "1536, 1536" not in page.split("const SHAPES")[1].split("};")[0].split("image:")[1]
    route = _read("routes/audio_routes.py")
    assert 'write = body.get("write", True) is not False' in route and "instrumental=instrumental" in route
