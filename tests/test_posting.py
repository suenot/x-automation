import subprocess

import pytest

from inbox_automation import InboxError, Post, Refused

from composer_page import ME, REFUSED, created
from x_automation import posting
from x_automation.inbox import NETWORK


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status = body, status

    async def json(self):
        import json
        return json.loads(self.body)


def test_the_network_offers_posts():
    assert [kind.id for kind in NETWORK.publishing.kinds] == ["text", "photo", "carousel", "video"]
    assert NETWORK.publishing.audiences == ("public",) and not NETWORK.publishing.ai_label


async def test_the_answer_names_the_post_or_refuses_it():
    assert await posting._created(Answer(created()), ME) == "https://x.com/max/status/555"
    with pytest.raises(Refused, match="duplicate"):
        await posting._created(Answer(REFUSED), ME)
    with pytest.raises(Refused):
        await posting._created(Answer("{}", 403), ME)
    for unclear in ("{}", created(author="2000")):
        with pytest.raises(InboxError) as caught:
            await posting._created(Answer(unclear), ME)
        assert caught.value.code == "POST_UNCONFIRMED" and not isinstance(caught.value, Refused)
    with pytest.raises(Exception):
        await posting._created(Answer("<html>", 500), ME)


def test_only_a_video_x_takes_passes(tmp_path):
    def video(name, seconds):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=64x64:r=1", "-t", str(seconds), "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", path], check=True)
        return Post(kind="video", text="", media=(path,), audience="public", ai_generated=False, folder=tmp_path)

    try:
        short, long = video("short.mp4", 2), video("long.mp4", 150)
    except FileNotFoundError:
        pytest.skip("needs ffmpeg")
    posting.check(short)
    with pytest.raises(InboxError) as caught:
        posting.check(long)
    assert (caught.value.code, caught.value.exit_code) == ("INVALID_MEDIA", 2)
