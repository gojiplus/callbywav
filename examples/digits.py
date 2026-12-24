"""Recognize one isolated number using a small English grammar."""


def asr(pcm):
    """Return a number from zero through ten or abstain."""
    from pocketsphinx import Decoder

    d = Decoder(lm=None, loglevel="FATAL")
    words = [
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
    ]
    d.add_jsgf_string(
        "num", "#JSGF V1.0; grammar num; public <n> = " + " | ".join(words) + ";"
    )
    d.activate_search("num")
    d.start_utt()
    d.process_raw(bytes(4800) + pcm + bytes(4800), False, True)
    d.end_utt()
    h = d.hyp()
    return words.index(h.hypstr) if h and h.hypstr in words else None
