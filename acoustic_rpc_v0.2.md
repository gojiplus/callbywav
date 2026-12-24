# Acoustic RPC · Draft 0.2

**23 December 2026 · Experimental file profile · Request and response**

One program builds a playable waveform that invokes a registered function. Another parses the waveform using a shared schema, applies a decoder to each field, and returns a playable waveform containing typed results, audio, or an error. No language model selects operations, assigns arguments or extracts intent. Only an explicitly marked speech field can enter speech recognition.

This is a standalone protocol proposal. It supersedes the conversational approach for this project. The accompanying Python package exercises one operation and the file format. It is a reference example for trusted fixtures, not a production server.

## 1. What is worth standardizing?

**The caller controls structure.** The receiver can establish the operation, field boundaries and intended representation without listening to the words. That makes it possible to keep a recording out of recognition, require exact digits for a code, or pick a vocabulary before decoding speech.

**The schema controls meaning.** A sound can mean “forward” for one field and “express” elsewhere. A sound that means “forward” in a command can occur freely inside a clip. An argument can appear between two recordings without relying on a unique separator.

**The carrier controls how symbols sound.** DTMF, frequency-shift keying or an agreed sound library can carry symbols. They do not by themselves specify field types, binding, responses or errors.

If both programs already have a reliable data channel, compare against the same typed contract sent as ordinary structured data plus audio attachments. That alternative retains the precise bindings and field-specific recognition. The additional reason to encode the structure acoustically is that the waveform must travel alone. Requiring the packet to be pleasant to hear adds a separate design constraint.

## 2. Four ways to say “forward”

| Representation | Caller supplies | Receiver does | Guarantee in an intact file |
|---|---|---|---|
| Exact value | UTF-8 text “forward” | Decode the standard value | Exact spelling |
| Schema enum | Integer 0 in a shared enumeration | Look up symbol 0 | Exact meaning for this schema |
| Registered sound | A specific two-tone recording | Compare the complete sample sequence with the field dictionary | Exact match or rejection |
| Speech | A person saying “forward” | Recognize only this field with its configured vocabulary | A hypothesis, possibly wrong |

A fifth representation, **clip**, returns the samples themselves. It has no symbolic interpretation. Each field accepts an explicit subset. Never silently fall back from failed sound recognition to speech or from a clip to a command.

## 3. The programming interface

Illustrative application code, beyond the low-level reference implementation:

```python
@app.route(1, schema=7)
def repeat(
    direction: Choice["forward", "reverse"],
    copies: Integer[1, 5],
    phrase: Clip,
) -> RepeatResult: ...
```

The application publishes a versioned schema to both peers before use. The generator assigns stable IDs, emits the allowed encodings and builds client helpers and validators. A developer explicitly assigns sound files to enum values. A caller can select an encoding per field. A numeric value already known to the program should normally use exact encoding.

The schema registry is scoped to the service selected by the host. A schema ID names one immutable revision including route IDs, field IDs, presence rules, types, dictionaries, normalizers, recognition profiles and response layouts. Never reuse an ID for different semantics. Two unrelated applications can both have a schema 7. To interoperate they must first agree on the registry. Unknown revisions fail. Applications must verify registry agreement at deployment. This prototype cannot detect conflicting definitions under the same ID.

### Example registry · schema 7, operation 1, /practice/repeat

| Direction | Field | Type and allowed representations |
|---|---|---|
| Request | 1 direction | Enum 0 forward or 1 reverse, or the corresponding registered sound |
| Request | 2 copies | Exact integer 1–5 or isolated English speech interpreted as an integer 1–5 |
| Request | 3 phrase | Clip of 1–160,000 samples, including silence or control sounds |
| Success | 1 summary | Exact map with copies as integer and direction as text |
| Success | 2 output | Clip of the transformed phrase with 3,200 zero samples between copies |
| Error | 1 code | Exact text containing a stable error identifier |

All fields above are required. No extra fields. Reverse operates on complete samples in reverse order before repetition. For this example only, forward is six copies of symbol 2 followed by six of symbol 8. Reverse swaps their order. Each lasts 120 ms. User-defined sounds can be any nonempty sequence of samples in the profile. Reject duplicate sound keys with conflicting meanings in the same field. Separate identities may share a prefix because field lengths are known.

## 4. Packet structure

A single WAV contains one message. All routing and field information lives in the waveform. WAV carries only its ordinary audio format. A receiver with just the sample sequence, profile and registry can recover the message.

### 4.1 Physical layout, in playback order

| Region | Representation | Length |
|---|---|---|
| Preamble and version | Control bytes 41 52 02 in hexadecimal | 3 bytes |
| Metadata length N | Unsigned big-endian integer | 2 bytes |
| Field directory and values | Deterministic CBOR | N bytes, 1–1,024 |
| Check | Big-endian unsigned CRC-32 | 4 bytes |
| Media | Concatenated raw sample spans for sound, speech and clip fields in field order | Exactly the declared number of samples |

The first four regions use the tone alphabet in §5. The CRC is the unsigned result of Python `zlib.crc32` over the decoded preamble, version, length, metadata and the complete raw little-endian media bytes in that order. Exclude the checksum itself and WAV headers. It detects accidental damage. It cannot authenticate a caller. Because the check precedes media, the encoder buffers or precomputes the complete packet.

There is no reserved waveform in media. The directory carries the boundaries. A separator alone cannot handle arbitrary embedded recordings unless the sender escapes collisions. Even the entire preamble is valid inside a clip. The receiver never scans media for control tokens.

### 4.2 Metadata

```text
[kind, schema_id, operation_id, request_id, fields]
fields = [[field_id, representation, payload], ...]
```

These are definite-length CBOR arrays. Use [RFC 8949 §4.2.1](https://www.rfc-editor.org/rfc/rfc8949.html#section-4.2.1) core deterministic encoding. Require shortest integers and lengths, canonical map ordering and no trailing encoded objects. Reject duplicate map keys, indefinite lengths, tags and floats.

- Kind 0 is a request, 1 success and 2 error. Responses echo the schema, operation and request IDs. The client must correlate all three and reject unexpected or duplicate completions.
- Schema and operation IDs are integers 1–65,535. Request IDs are 0–4,294,967,295 and unique among outstanding calls on this connection. They are correlation labels only.
- Up to 32 fields, IDs 1–255 in strictly ascending order. Missing optional fields differ from explicit null. Treat booleans as a distinct type from integers.
- The maximum packet duration is 120 seconds. All media lengths count mono samples, never bytes or milliseconds. Empty media is invalid. The sum must exhaust the raw region exactly.

| Tag | Name | Directory payload |
|---:|---|---|
| 0 | VALUE | Null, boolean, signed 64-bit integer, UTF-8 string, bytes, array or text-keyed map. Maximum nesting depth 8 with the root at depth 0. |
| 1 | ENUM | Unsigned 16-bit index in this field’s immutable dictionary |
| 2 | SOUND | Sample count of the following registered waveform span |
| 3 | SPEECH | Sample count of the span to pass to the named recognizer |
| 4 | CLIP | Sample count of the opaque recording |

“Following” refers to the next unconsumed span in the media region. Nested structured values use tag 0. Keep media in top-level fields in this revision. Dates, money and decimal quantities require declared conventions, such as a map with currency and integer minor units. Reject unknown tags. A future schema can extend application values without changing physical framing.

## 5. Reference carrier F16 · intact files only

Use a mono 16,000 Hz signed PCM16 little-endian WAV. Sample 0 begins the first symbol. No leading silence, intersymbol gaps or trailing padding in the PCM. Version 2 has one required carrier. A future alternative needs a common bootstrap or explicit out-of-band profile selection.

Encode each control byte as two four-bit symbols, high nibble first. Symbol k in 0–15 is 160 samples long. For sample i in 0–159 emit

```text
round_to_nearest_even(4096 × sin(2π × (5 + k) × i / 160))
```

Start phase at zero for each symbol. Frequencies span 500 to 2,000 Hz in 100 Hz steps. A control byte lasts 20 ms. The bundled implementation compares each 160-sample window with 16 canonical templates. The reference samples in symbols.pcm, in ascending k, are authoritative for cross-platform rounding. Media spans use their original PCM directly. The example uses no acoustic classifier for these canonical symbols.

**Exact files are the easy case.** This is deliberately an inexpensive parser for an aligned digital file. Even gain adjustment, leading silence or a lossy codec can make a valid packet unreadable. The exact sample check is intentionally strict. Passing these tests establishes nothing about telephone or speaker-to-microphone reliability.

### Time and size

For metadata length N and total media length M samples, playback takes `0.020 × (9 + N) + M / 16000` seconds. Control data alone expands one byte to 640 PCM bytes. A 100-byte directory costs 2.18 seconds before the first clip. File decoding can run faster than playback. Live audio links pay the full duration.

A shared enum of four choices needs two bits in an ideal fixed-width code. In this format a small index occupies one CBOR byte, plus field framing. A 120 ms custom sound costs more than that index. Its benefits may be recognition by a listener and compatibility with existing sounds. Test those rather than assuming compression.

## 6. Processing rules

1. Check the WAV profile, duration, version and bounded metadata length. Check canonical tones and integrity before decoding metadata. Drop malformed envelopes without dispatch.
2. Enforce the structural limits while decoding. Resolve the service registry, schema and operation. Validate field order, presence, representation and allowed lengths. An error response has exactly field 1, tag 0, string code.
3. Slice media by sample counts. Decode values and enums. Match registered sounds only within the appropriate dictionary. Validate all deterministic constraints before calling a recognizer.
4. Pass each speech span separately to the field-specific recognizer. The application must handle abstention, invalid output and ambiguous candidates. There is no route recognition. A recognition error can still produce an in-range value. For exact operations exclude speech or require independent verification.
5. Revalidate bound values. The host must separately handle authentication, authorization and duplicate execution. Invoke only an approved handler. The example is a pure local transformation. Return a success or a typed error under the same IDs.

The example uses `unknown_route`, `fields`, `mode`, `symbol`, `speech_disabled`, `unclear` and `count`. Never invoke a handler on a rejected packet. Never interpret an inbound reply as another call. For untrusted inputs use a resource-bounded CBOR reader, hardened WAV parsing and an authenticated outer channel. The educational checker uses a general-purpose decoder and checks some limits after deserialization. Keep it offline.

## 7. Worked test vector

The sender invokes schema 7, operation 1, request 42. This directory is displayed in diagnostic notation.

```text
[0, 7, 1, 42, [[1, 2, 1920], [2, 0, 3], [3, 4, 11330]]]
```

The first 32 control bytes are 0.640 seconds of audible data. Then come the 1,920-sample custom forward signal and the 11,330-sample recording of “practice.” The integer 3 was in the directory. The recording is the argument itself. No speech recognizer runs.

| File | Control bytes | Duration | What happens |
|---|---:|---:|---|
| exact_request.wav | 32 | 1.468125 s | Custom sound + integer + raw clip |
| spoken_request.wav | 34 | 2.154375 s | Same custom sound, isolated spoken “three,” same raw clip |
| exact_reply.wav | 52 | 3.564375 s | Typed map and 40,390 samples of output |
| spoken_reply.wav | 52 | 3.564375 s | Identical output on the supplied speech fixture |

The exact request’s control bytes, including CRC, in hexadecimal:

```text
415202001785000701182a8383010219078083020003830304192c42d157ec58
```

In the speech variant row 2 is `[2,3,10340]`. The speaker hears “three” between the custom sound and the raw clip. In the reply the structured map is `{"copies":3,"direction":"forward"}`. An application can extract the returned clip and play it alone. A person listening to the whole file hears a data burst first. The complete object is machine-readable, and its media is human-listenable. The tones alone do not explain the structured fields to an untrained listener.

## 8. DTMF and alternatives

| Approach | Where it fits | Main limitation |
|---|---|---|
| DTMF | Human keypad selection, short IDs, familiar telephone signaling. The full 16-symbol set can represent four bits per symbol. | Common keypads expose 12. Telephone systems may deliver events outside the waveform. Verify the receiving interface. |
| Fixed aligned tones in this draft | Test vectors, explicit acoustic syntax, deterministic offline decoding | Fragile under audio transformations, expensive in sound duration |
| Data-over-sound modem | Experiments over speakers or microphones. [ggwave](https://github.com/ggerganov/ggwave) documents FSK and error correction. | Adds synchronization and coding overhead. A modem for metadata alone cannot keep arbitrary recorded media sample-exact over a room. |
| Ordinary binary envelope with audio parts | Both peers share a reliable digital channel | A recording stripped to its waveform loses the external structure. |

[ITU-T Q.23](https://www.itu.int/rec/T-REC-Q.23/en) specifies push-button telephone characteristics. [RFC 4733](https://www.rfc-editor.org/rfc/rfc4733.html) describes telephone events in RTP. [VoiceXML §2.3.6](https://www.w3.org/TR/voicexml20/#dml2.3.6) already supports recording with keypad termination. The design borrows the principle of explicit control symbols. It makes no novelty claim about tone signaling.

## 9. Decision before a live profile

Keep two guarantees separate. An intact file should yield exact typed data and exact PCM. A future physical link should recover exact control data or reject, align sound spans within a stated tolerance and report media degradation. The current CRC over raw samples makes it unsuitable for that link. A live revision needs independent control integrity, synchronization, drift correction and an explicit policy for uncertain sound matches.

Compare three senders with the same application schema and recordings. Use conventional metadata plus files, this acoustic profile, and a modem carrying only control data with synchronized media markers. Test intact WAV, codec round trips, gain, cropped starts, noise and real room playback. Measure incorrect accepted calls separately from rejections, recognition mistakes, boundary error, total playback time and cost. Include clips containing the preamble, spoken commands, unknown dictionary sounds and overlapping dictionary entries.

**Investment rule.** If the application always retains metadata, ship the typed bindings and field decoders first. Invest in the waveform carrier when the receiver actually gets only sound and the value of preserving the invocation exceeds the added duration and failure rate.

### Observed behavior on one fixture

Using FFmpeg 7.1.6 and the exact request, the original and a FLAC round trip decoded identically. Prepending 10 ms of silence, halving amplitude and transcoding via 24 kb/s Opus each caused rejection at the tone check. These are deterministic demonstrations of this profile’s limitations. They provide no comparative estimate for DTMF or other modulation schemes. No room or phone test was run.
