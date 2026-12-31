"""Portable media entry-point proof; only synthetic content and local helpers."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import unittest

from pentad_tools.catalog import TOOLS, validate_options
from pentad_tools.engine import pentad_file_tool
from pentad_tools.engine import pentad_tool_speech as speech
from pentad_tools.engine import pentad_tool_core as core
import test_standalone as standalone

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires native FFmpeg")
class MediaOwnerTests(unittest.TestCase):
    setUp = standalone.Contract.setUp
    job = standalone.Contract.job
    run_raw = standalone.Contract.run_raw

    def video(self, name="Київ ; - clip.mp4", tall=False, audio=True):
        target = self.root/name
        base = "color=c=blue:s=180x390:d=1.5:r=8" if tall else "testsrc2=duration=1.5:size=320x180:rate=8"
        command = ["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",base]
        if audio:
            command += ["-f","lavfi","-i","sine=frequency=440:duration=1.5","-f","lavfi","-i","sine=frequency=880:duration=1.5","-map","0:v","-map","1:a","-map","2:a","-c:a","aac"]
        if tall:
            command += ["-vf","drawbox=x=0:y=0:w=iw:h=20:color=red:t=fill"]
        subprocess.run([*command,"-c:v","libx264","-pix_fmt","yuv420p","-shortest",str(target)],check=True)
        return target

    def probe(self, path):
        return json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)]))

    def assert_clean(self):
        self.assertFalse(list(self.root.glob(".pentad-tool-*")))

    @unittest.skipUnless(shutil.which("fc-match"), "Caption needs Fontconfig")
    def test_vertical_crop_blur_literal_caption_and_audio_mix(self):
        src=self.video()
        original=hashlib.sha256(src.read_bytes()).digest()
        for fit in ("crop","blur"):
            response=self.job("media.vertical",[src],fit=fit,marks="on",title="Київ 100% %{pts}: '; [safe]",start="0.2",end="0.9")
            self.assertTrue(response["ok"],response)
            target=self.root/response["outputs"][0]["name"]
            probes=self.probe(target)
            v=[s for s in probes["streams"] if s["codec_type"]=="video"]
            a=[s for s in probes["streams"] if s["codec_type"]=="audio"]
            self.assertEqual((v[0]["width"],v[0]["height"]),(1080,1920))
            self.assertEqual(len(a),1)
            self.assertLess(float(probes["format"]["duration"]),1.05)
        self.assertEqual(hashlib.sha256(src.read_bytes()).digest(),original)
        self.assert_clean()

    def test_vertical_portrait_fit_preserves_top_and_crop_not_stretched(self):
        src=self.video("portrait.mp4",tall=True,audio=False)
        response=self.job("media.vertical",[src],fit="blur",marks="off")
        self.assertTrue(response["ok"],response)
        output=self.root/response["outputs"][0]["name"]
        pixel=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(output),"-frames:v","1","-vf","crop=2:2:540:8","-f","rawvideo","-pix_fmt","rgb24","-"])
        self.assertGreater(pixel[0],180)
        self.assertLess(pixel[2],80)
        response=self.job("media.vertical",[src],fit="crop",marks="off")
        self.assertTrue(response["ok"],response)
        output=self.root/response["outputs"][0]["name"]
        self.assertFalse(any(s["codec_type"]=="audio" for s in self.probe(output)["streams"]))
        self.assert_clean()

    def test_media_rejects_playlist_and_invalid_caption_before_render(self):
        path=self.root/"playlist.mp4"
        path.write_text("#EXTM3U\n#EXTINF:5,fixture\nhttps://invalid.example/private.mp4\n")
        result=self.job("media.vertical",[path])
        self.assertFalse(result["ok"],result)
        self.assertFalse(self.job("media.vertical",[path],title="bad\ncaption")["ok"])
        self.assert_clean()

    def install_whisper(self, mode="normal"):
        bin=self.root/"bin"
        bin.mkdir(exist_ok=True)
        log=self.root/"whisper.log"
        pid=self.root/"speech-child.pid"
        fake=bin/"whisper-ctranslate2"
        fake.write_text(f"""#!{sys.executable}
import json,os,sys,time,wave,pathlib
args=sys.argv[1:]
names=args[:args.index('--model')]
assert args[args.index('--local_files_only')+1]=='True'
assert os.environ['HF_HUB_OFFLINE']=='1'
assert os.environ['HF_HUB_DISABLE_TELEMETRY']=='1'
assert 'HF_TOKEN' not in os.environ and 'OPENAI_API_KEY' not in os.environ and 'HTTPS_PROXY' not in os.environ
assert all(pathlib.Path(n).name==n and n.startswith('speech-') for n in names)
for n in names:
    with wave.open(n,'rb') as w: assert (w.getframerate(),w.getnchannels(),w.getsampwidth())==(16000,1,2)
with open({str(log)!r},'a') as f: f.write(json.dumps(names)+'\\n')
if {mode!r}=='block':
    pathlib.Path({str(pid)!r}).write_text(str(os.getpid()))
    time.sleep(120)
if {mode!r}=='fail':
    print('synthetic private transcript',file=sys.stderr);sys.exit(1)
folder=pathlib.Path(args[args.index('--output_dir')+1])
for n in names:
    words=[{{'word':' Привіт','start':0.1,'end':0.3}},{{'word':' & <safe>','start':0.35,'end':0.6}}]
    if {mode!r}=='bad': words[0]['start']=float('nan')
    if {mode!r}=='empty': words=[]
    result={{'language':'uk','segments':[{{'words':words}}]}}
    (folder/(pathlib.Path(n).stem+'.json')).write_text(json.dumps(result),encoding='utf-8')
""")
        fake.chmod(0o700)
        self.env["PATH"]=str(bin)+os.pathsep+self.env.get("PATH","")
        self.env["HF_TOKEN"]="synthetic-only"
        self.env["OPENAI_API_KEY"]="synthetic-only"
        self.env["HTTPS_PROXY"]="http://invalid.example"
        return log,pid

    def test_subtitles_batch_single_model_process_unicode_no_overwrite(self):
        first=self.video("one.mp4")
        second=self.video("two.mp4")
        (self.root/"one.vtt").write_bytes(b"existing")
        log,_=self.install_whisper()
        result=self.job("media.subtitles",[first,second],language="uk",format="vtt",words="5",burn="no")
        self.assertTrue(result["ok"],result)
        self.assertEqual(len(result["outputs"]),2)
        self.assertEqual(len(log.read_text().splitlines()),1)
        self.assertEqual(len(json.loads(log.read_text())),2)
        self.assertEqual((self.root/"one.vtt").read_bytes(),b"existing")
        for item in result["outputs"]:
            p=self.root/item["name"]
            self.assertIn("WEBVTT",p.read_text())
            self.assertIn("Привіт &amp; &lt;safe&gt;",p.read_text())
            self.assertEqual(p.stat().st_mode & 0o777,0o600)
        self.assert_clean()

    def test_real_ffmpeg_burn_after_fake_transcription(self):
        src=self.video()
        self.install_whisper()
        result=self.job("media.subtitles",[src],format="srt",burn="yes")
        self.assertTrue(result["ok"],result)
        output=self.root/result["outputs"][0]["name"]
        self.assertTrue(any(s["codec_type"]=="video" for s in self.probe(output)["streams"]))
        self.assertEqual(output.stat().st_mode & 0o777,0o600)
        self.assert_clean()

    def test_transcription_failures_invalid_empty_and_redacted(self):
        src=self.video()
        for mode in ("bad","empty","fail"):
            self.install_whisper(mode)
            response=self.job("media.subtitles",[src])
            self.assertFalse(response["ok"],response)
            self.assertNotIn("synthetic private transcript",json.dumps(response))
            self.assert_clean()
        self.assertFalse(list(self.root.glob("*.srt")))

    def test_silence_two_pass_subtitle_alignment_real_ffmpeg_editor_fixture(self):
        src=self.video()
        log,_=self.install_whisper()
        fake=self.root/"bin"/"auto-editor"
        fake.write_text(f"""#!{sys.executable}
import subprocess,sys
args=sys.argv[1:]
assert '--add-in' in args and '--no-open' in args and '--no-cache' in args
assert '0.000sec,0.720sec' in args
out=args[args.index('-o')+1]
subprocess.run(['ffmpeg','-nostdin','-v','error','-i',args[0],'-t','0.8','-map','0:v:0','-map','0:a:0','-c:v','libx264','-c:a','aac',out],check=True)
""")
        fake.chmod(0o700)
        response=self.job("media.silence",[src],language="uk",padding="normal",subtitles="yes")
        self.assertTrue(response["ok"],response)
        self.assertEqual(len(response["outputs"]),2)
        self.assertEqual(len(log.read_text().splitlines()),2)
        output=self.root/response["outputs"][0]["name"]
        self.assertLess(float(self.probe(output)["format"]["duration"]),1.05)
        self.assertIn("00:00:00,600",(self.root/response["outputs"][1]["name"]).read_text())
        self.assert_clean()

    @unittest.skipUnless(shutil.which("auto-editor"), "Requires actual auto-editor")
    def test_real_auto_editor_with_synthetic_silence_and_spoken_ranges(self):
        import wave, math, array
        source=self.root/"silence.wav"
        with wave.open(str(source),"wb") as w:
            w.setparams((1,2,16000,0,"NONE","not compressed"))
            samples=array.array("h",(int(10000*math.sin(2*math.pi*440*i/16000))
                                    if .1<=i/16000<.65 or 2.75<=i/16000<3.25 else 0
                                    for i in range(16000*4)))
            w.writeframes(samples.tobytes())
        before=source.read_bytes()
        self.install_whisper()
        response=self.job("media.silence",[source],padding="normal",subtitles="no")
        self.assertTrue(response["ok"],response)
        output=self.root/response["outputs"][0]["name"]
        duration=float(self.probe(output)["format"]["duration"])
        self.assertGreater(duration,.7)
        self.assertLess(duration,3.0)
        self.assertEqual(source.read_bytes(),before)
        self.assertEqual(output.stat().st_mode & 0o777,0o600)
        self.assert_clean()

    def test_cancel_stops_speech_child_and_removes_private_audio(self):
        src=self.video()
        _,pid_file=self.install_whisper("block")
        from pentad_tools.cli import runner_argv
        proc=subprocess.Popen(runner_argv(),cwd=self.root,env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            proc.stdin.write(json.dumps({"operation":"media.subtitles","inputs":[src.as_uri()],"options":{}}).encode());proc.stdin.close()
            end=time.monotonic()+8
            while not pid_file.exists() and time.monotonic()<end:
                time.sleep(.025)
            self.assertTrue(pid_file.exists())
            pid=int(pid_file.read_text())
            proc.terminate();proc.wait(timeout=5)
            response=json.loads(proc.stdout.read())
            self.assertTrue(response.get("cancelled"),response)
            self.assertEqual(proc.stderr.read(),b"")
            with self.assertRaises(ProcessLookupError):os.kill(pid,0)
            self.assert_clean()
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            for pipe in (proc.stdout,proc.stderr):pipe.close()

    def test_words_bounds_and_readable_cues(self):
        data={"segments":[{"words":[{"word":" a","start":0,"end":.2},{"word":" b","start":2.0,"end":2.3}]}]}
        words=speech.words_of(data,3)
        self.assertEqual(speech.cues(words,7),[(0.0,0.2,"a"),(2.0,2.3,"b")])
        for bad in (float("nan"),float("inf"),10**400,-1):
            data["segments"][0]["words"][0]["start"]=bad
            with self.assertRaises(core.ToolError):speech.words_of(data,3)
