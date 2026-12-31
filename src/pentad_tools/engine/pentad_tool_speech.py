"""Local-only speech operations, extracted from the Shell's file tools.

A trusted installed whisper-ctranslate2 CLI must have its model pre-provisioned.
Batch subtitles share a single model load. Auto-editor remains optional for cuts.
Media decoding, transcripts and generated outputs stay inside the owned Job.
"""
import json
import html
import os
import re
import stat
import shutil
import time
import wave

from .pentad_tool_core import ToolError, check_cancelled, choice, each, reporter, run, split_name
from .pentad_tool_media import _ffmpeg, _duration, LOCAL_MEDIA

WHISPER = 'whisper-ctranslate2'
AUTO_EDITOR = 'auto-editor'
INSTALL = {
    WHISPER: 'Subtitles need whisper-ctranslate2. Install it with: pipx install whisper-ctranslate2',
    AUTO_EDITOR: 'Trimming silence needs auto-editor. Install it with: pipx install auto-editor',
}
from pentad_tools.catalog import SPEECH_LANGUAGES as LANGUAGES
# Seconds kept before and after every spoken word, so quiet word endings are never cut off.
PADDING = {'small': 0.06, 'normal': 0.12, 'loose': 0.25}
TRANSCRIBE_TIMEOUT = 3 * 3600
MAX_AUDIO_SECONDS = 3 * 3600
MAX_TRANSCRIPT_BYTES = 16 * 1024 ** 2
MAX_WORDS = 100_000
MAX_SPANS = 4096


def _remaining(deadline):
    check_cancelled()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ToolError('Speech operation timed out', reason='timeout')
    return remaining


def _offline_env(cwd):
    # Keep only executable/locale/local-cache context, never inherited
    # credentials, remote endpoints or proxy settings. Private temporary
    # files belong to this Job, not a global writable cache.
    allowed = {'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'XDG_CACHE_HOME',
               'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'HF_HOME', 'HF_HUB_CACHE',
               'HUGGINGFACE_HUB_CACHE', 'TRANSFORMERS_CACHE', 'LD_LIBRARY_PATH',
               'VIRTUAL_ENV'}
    env = {key: value for key, value in os.environ.items() if key in allowed or key.startswith('LC_')}
    env.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
               HF_HUB_DISABLE_IMPLICIT_TOKEN='1', TRANSFORMERS_OFFLINE='1',
               TMPDIR=str(cwd), TMP=str(cwd), TEMP=str(cwd))
    return env


def _program(argv, cwd, deadline):
    try:
        return run(argv, cwd, _remaining(deadline), max_output=512 * 1024, env=_offline_env(cwd))
    except ToolError as error:
        if error.reason == 'unavailable' and argv[0] in INSTALL:
            raise ToolError(INSTALL[argv[0]], reason='unavailable') from None
        if error.reason == 'timeout':
            raise
        if argv[0] == WHISPER:
            raise ToolError('Local transcription failed. Install a compatible whisper-ctranslate2 and pre-cache the small model; no download was attempted by Pentad.') from None
        raise ToolError('Local silence editor failed; check the installed auto-editor version') from None


def _private_json(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as raw:
            info = os.fstat(raw.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_TRANSCRIPT_BYTES:
                raise ValueError()
            data = raw.read(MAX_TRANSCRIPT_BYTES + 1)
            if len(data) > MAX_TRANSCRIPT_BYTES:
                raise ValueError()
        return json.loads(data)
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise ToolError('Local transcription produced no valid bounded result; check the cached small model') from None


def _spoken_audio(job, name, index, deadline):
    # A local, self-contained mono PCM fixture prevents the speech helper
    # from opening a user-supplied playlist/URL or arbitrary media demuxer.
    duration = _duration(job, name, required=True, local=True)
    if duration > MAX_AUDIO_SECONDS:
        raise ToolError('Speech input is limited to three hours')
    audio = job.scratch(f'speech-{index}.wav')
    try:
        _ffmpeg(job, [*LOCAL_MEDIA, '-i', name, '-map', '0:a:0', '-vn', '-sn', '-dn',
                      '-map_metadata', '-1', '-t', str(MAX_AUDIO_SECONDS), '-af', 'aresample=16000:async=1:first_pts=0', '-ac', '1', '-ar', '16000',
                      '-c:a', 'pcm_s16le', '-fs', str(MAX_AUDIO_SECONDS * 32000 + 65536), audio.name], timeout=_remaining(deadline))
        audio.chmod(0o600)
        # Reject malformed/truncated or unexpectedly large normalized output.
        with wave.open(str(audio), 'rb') as data:
            if data.getnchannels() != 1 or data.getsampwidth() != 2 or data.getframerate() != 16000:
                raise ValueError()
            actual = data.getnframes() / 16000.0
            if not 0 < actual <= MAX_AUDIO_SECONDS or actual > duration + max(1.0, duration * 0.02):
                raise ValueError()
        if audio.stat().st_size > MAX_AUDIO_SECONDS * 32000 + 65536:
            raise ValueError()
    except (wave.Error, ValueError, EOFError):
        raise ToolError('Could not prepare local audio for transcription') from None
    return audio, actual


def transcribe_many(job, names, options, deadline, *, batch='first'):
    """One local model load for the batch, unique neutral input/output names."""
    if shutil.which(WHISPER) is None:
        raise ToolError(INSTALL[WHISPER], reason='unavailable')
    language = choice(options, 'language', LANGUAGES, 'auto')
    folder = job.scratch('transcripts-' + batch)
    folder.mkdir(mode=0o700)
    audios = [_spoken_audio(job, name, f'{batch}-{index}', deadline) for index, name in enumerate(names)]
    argv = [WHISPER, *[path.name for path, _ in audios], '--model', 'small',
            '--local_files_only', 'True', '--output_dir', str(folder), '--output_format', 'json',
            '--word_timestamps', 'True', '--vad_filter', 'True', '--device', 'cpu', '--compute_type', 'int8',
            '--threads', str(min(4, os.cpu_count() or 1)), '--verbose', 'False']
    if language != 'auto':
        argv += ['--language', language]
    try:
        _program(argv, job.work, deadline)
        results = []
        for path, duration in audios:
            _remaining(deadline)
            data = _private_json(folder / (path.stem + '.json'))
            words = words_of(data, duration)
            detected = data.get('language') if isinstance(data, dict) else None
            results.append((words, detected if detected in LANGUAGES else None, duration))
        return results
    finally:
        for path, _ in audios:
            path.unlink(missing_ok=True)


def words_of(result, duration=MAX_AUDIO_SECONDS):
    """Bound and validate external timestamps before a cue or edit is built."""
    if not isinstance(result, dict) or not isinstance(result.get('segments'), list):
        raise ToolError('Invalid local transcription result')
    words = []
    previous = 0.0
    for segment in result['segments']:
        check_cancelled()
        if not isinstance(segment, dict) or not isinstance(segment.get('words'), list):
            raise ToolError('Invalid local transcription result')
        for item in segment['words']:
            if not isinstance(item, dict) or not isinstance(item.get('word'), str):
                raise ToolError('Invalid local transcription word')
            start, end = item.get('start'), item.get('end')
            if not all(type(value) in (int, float) and 0 <= value <= duration + 0.25 for value in (start, end)):
                raise ToolError('Invalid local transcription timestamp')
            if not 0 <= start <= end <= duration + 0.25 or start + 0.001 < previous:
                raise ToolError('Local transcription timestamps are out of range or order')
            previous = start
            word = item['word']
            if len(word) > 512 or any(0xD800 <= ord(ch) <= 0xDFFF for ch in word):
                raise ToolError('Invalid local transcription word')
            # Newlines and control characters must not inject subtitle cues.
            word = re.sub(r'[\x00-\x1f\x7f]+', ' ', word)
            if word.strip():
                words.append({'word': word, 'start': min(float(start), duration), 'end': min(float(end), duration)})
            if len(words) > MAX_WORDS:
                raise ToolError('Local transcription exceeds word limit')
    return words


def cues(words, per_cue):
    """Readable short lines, with gaps and long phrases split into cues."""
    groups = []
    chunk = []
    for word in words:
        if chunk and (len(chunk) >= per_cue or word['start'] - chunk[-1]['end'] > 1.2
                      or word['end'] - chunk[0]['start'] > 6.0):
            groups.append(chunk)
            chunk = []
        chunk.append(word)
    if chunk:
        groups.append(chunk)
    lines = []
    for index, chunk in enumerate(groups):
        start = chunk[0]['start']
        end = max(word['end'] for word in chunk)
        if index + 1 < len(groups):
            end = min(end, groups[index + 1][0]['start'])
        text = ''.join(word['word'] for word in chunk).strip()
        # Prevent subtitle markup and ASS override sequences becoming styling.
        text = html.escape(text, quote=False).replace('{\\', '｛\\')
        if text and round(end * 1000) > round(start * 1000):
            lines.append((start, end, text))
    return lines


def timestamp(seconds, separator):
    milliseconds = int(round(max(0.0, seconds) * 1000))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    whole, milliseconds = divmod(milliseconds, 1000)
    return f'{hours:02}:{minutes:02}:{whole:02}{separator}{milliseconds:03}'


def subtitle_text(lines, kind):
    if kind == 'vtt':
        body = '\n'.join(f'{timestamp(start, ".")} --> {timestamp(end, ".")}\n{text}\n' for start, end, text in lines)
        return 'WEBVTT\n\n' + body
    return '\n'.join(f'{number}\n{timestamp(start, ",")} --> {timestamp(end, ",")}\n{text}\n'
                     for number, (start, end, text) in enumerate(lines, 1))


def keep_spans(words, pad, duration=MAX_AUDIO_SECONDS):
    """The stretches auto-editor must keep: every word with `pad` seconds around it, overlaps merged."""
    spans = []
    for word in words:
        start, end = max(0.0, word['start'] - pad), min(duration, word['end'] + pad)
        if spans and start <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    return spans


def _no_speech():
    return ToolError('No speech found; nothing was made', reason='invalid-input')


def _publish_text(job, path, lines, kind):
    path.write_text(subtitle_text(lines, kind), encoding='utf-8')
    path.chmod(0o600)


def media_subtitles(job, options):
    kind = choice(options, 'format', ('srt', 'vtt'), 'srt')
    per_cue = int(choice(options, 'words', ('5', '7', '12'), '7'))
    burn = choice(options, 'burn', ('no', 'yes'), 'no')
    deadline = time.monotonic() + TRANSCRIBE_TIMEOUT
    names = [job.link(path) for path in job.inputs]
    results = transcribe_many(job, names, options, deadline)
    for index, path in enumerate(each(job.inputs)):
        name = names[index]
        words, _, _ = results[index]
        lines = cues(words, per_cue)
        if not lines:
            raise _no_speech()
        stem = split_name(path.name)[0]
        if burn == 'yes':
            subtitle = job.scratch(f'cues-{index}.srt')
            _publish_text(job, subtitle, lines, 'srt')
            out = job.scratch(name + '.subtitled.mp4')
            try:
                _ffmpeg(job, [*LOCAL_MEDIA, '-i', name, '-map', '0:v:0', '-map', '0:a?',
                              '-vf', f'subtitles={subtitle.name}', '-map_metadata', '-1', '-c:v', 'libx264',
                              '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                              '-movflags', '+faststart', out.name], timeout=_remaining(deadline))
            except ToolError as error:
                if error.reason in ('unavailable', 'timeout'):
                    raise
                raise ToolError('Could not burn subtitles; select video and an FFmpeg build with libass') from None
            out.chmod(0o600)
            job.publish(out, stem + '-subtitled', '.mp4')
        else:
            out = job.scratch(name + '.' + kind)
            _publish_text(job, out, lines, kind)
            job.publish(out, stem, '.' + kind)
        reporter()(1.0)
    return {}


def media_silence(job, options):
    pad = PADDING[choice(options, 'padding', tuple(PADDING), 'normal')]
    with_subtitles = choice(options, 'subtitles', ('no', 'yes'), 'no') == 'yes'
    deadline = time.monotonic() + TRANSCRIBE_TIMEOUT
    report = reporter()
    if shutil.which(AUTO_EDITOR) is None:
        raise ToolError(INSTALL[AUTO_EDITOR], reason='unavailable')
    path = job.inputs[0]
    name = job.link(path)
    stem, suffix = split_name(path.name)
    suffix = suffix.lower() or '.mp4'
    if suffix not in ('.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.ogv', '.wav', '.flac', '.mp3', '.ogg', '.m4a', '.opus'):
        raise ToolError('Unsupported output container for silence trimming')
    report(0.02)
    words, language, duration = transcribe_many(job, [name], options, deadline)[0]
    spans = keep_spans(words, pad, duration)
    if not spans:
        raise ToolError('No speech found; nothing was cut', reason='invalid-input')
    if len(spans) > MAX_SPANS:
        raise ToolError('Too many speech ranges; trim a shorter selection first')
    report(0.4)
    out = job.scratch(name + '.cut' + suffix)
    argv = [AUTO_EDITOR, name, '--margin', '0.15s', '--add-in', *[f'{start:.3f}sec,{end:.3f}sec' for start, end in spans],
            '-o', out.name, '--no-open', '--no-cache']
    _program(argv, job.work, deadline)
    check_cancelled()
    # Check the output is a real regular file from the local editor before
    # a second transcription or publication; never follow a generated link.
    try:
        if not stat.S_ISREG(out.lstat().st_mode):
            raise OSError()
    except OSError:
        raise ToolError('Local silence editor did not produce a regular media file') from None
    _duration(job, out.name, required=True, local=True)
    out.chmod(0o600)
    report(0.8 if with_subtitles else 0.95)
    if with_subtitles:
        # The editor makes its own loudness decisions. Transcribe the actual
        # result again to align the subtitles rather than guessing its mapping.
        again = dict(options, language=language or options.get('language', 'auto'))
        cut_words, _, _ = transcribe_many(job, [out.name], again, deadline, batch='cut')[0]
        lines = cues(cut_words, 7)
        if not lines:
            raise _no_speech()
        subtitles = job.scratch(name + '.cut.srt')
        _publish_text(job, subtitles, lines, 'srt')
        job.publish(out, stem + '-cut', suffix)
        job.publish(subtitles, stem + '-cut', '.srt')
    else:
        job.publish(out, stem + '-cut', suffix)
    report(1.0)
    return {}
