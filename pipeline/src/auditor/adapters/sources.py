"""Read the pinned academic source through the existing bounded pipeline reader."""


def stream_frozen_source(consume, sha):
    from sources import stream
    from common import URL
    return stream(URL,consume,512*1024*1024,sha)
