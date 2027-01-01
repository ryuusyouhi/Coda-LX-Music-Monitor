import sys, subprocess, json, unittest, socket
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import media_guard as m
import playlist_probe as playlist
import movie_http as http

URL="https://example.org/video.ts"

class Security(unittest.TestCase):
    def test_addresses(self):
        for host in ("127.0.0.1","169.254.169.254","10.0.0.1","198.18.0.1","::1","fd00::1","168.63.129.16"):
            self.assertFalse(http.public_ip(host))
            with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",(ip,443)) for ip in ("8.8.8.8",host)]):
                with self.assertRaises(ValueError):
                    http.resolve("example.org",443)

    def test_policy(self):
        self.assertEqual(m.checked(URL),URL)
        with self.assertRaises(ValueError):
            http.canonical(URL)
        for u in ["file:///video.ts","http://localhost/a",URL+"?private=example","https://user@example.org/a","https://example.org/a.jar","https://example.org/a.js/video.ts"]:
            with self.assertRaises(ValueError):
                m.checked(u)

    def test_redirect(self):
        reader=m.Reader()
        with patch.object(reader.client,"allowed",return_value=True), patch.object(reader.client,"one",return_value=("", "http://169.254.169.254/a")) as get:
            with self.assertRaises(ValueError):
                reader.read(URL)
            self.assertEqual(get.call_count,1)

    def test_html_and_budget(self):
        reader=m.Reader()
        with patch.object(reader.client,"get",return_value=http.Reply(URL,b"<html>error",{"http":200})):
            with self.assertRaises(ValueError):
                reader.read(URL)
        reader.remaining=0
        with self.assertRaises(ValueError):
            reader.read(URL)

    def test_playlist(self):
        reader=m.Reader()
        with patch.object(reader,"read",side_effect=[(URL,b"#EXTM3U\n#EXT-X-STREAM-INF:PROGRAM-ID=1\nlow/a.m3u8"),("https://example.org/low/a.m3u8",b"#EXTM3U\n#EXT-X-TARGETDURATION:5\n1.ts"),(URL,b"sample")]) as get:
            self.assertEqual(reader.media(URL),b"sample")
            get.assert_called_with("https://example.org/low/1.ts")
        for bad in ("file:///tmp/a","http://127.0.0.1/a",'#EXT-X-KEY:URI="file:///a"'):
            with patch.object(reader,"read",return_value=(URL,("#EXTM3U\n#EXT-X-TARGETDURATION:5\n"+bad).encode())):
                with self.assertRaises(ValueError):
                    reader.media(URL)

    def test_rotation(self):
        text="#EXTM3U\n"+"".join(f"#EXTINF:-1,{i}\n{i}.ts\n" for i in range(12))
        groups=[playlist.samples(text,URL,99,i) for i in range(12)]
        self.assertEqual(max(map(len,groups)),5)
        self.assertEqual(len({g[0]["name"] for g in groups}),12)
        self.assertFalse(playlist.samples("<html>",URL,5))

    def test_redaction(self):
        result=m.probe(dict(name=URL,url=URL+"?private=example"),5)
        self.assertNotIn("example",json.dumps(result))
        self.assertFalse(result["decode_ok"])

    def test_decoder(self):
        data=subprocess.check_output([m.binary("ffmpeg"),"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=25","-f","lavfi","-i","sine=frequency=500","-t","6","-c:v","mpeg2video","-c:a","mp2","-f","mpegts","pipe:1"],timeout=15)
        r=m.decode(data,5)
        print(r)
        self.assertTrue(r["decode_ok"])
        self.assertGreaterEqual(min(r["video_decoded_ms"],r["audio_decoded_ms"]),5000)
        self.assertFalse(m.decode(data[:len(data)//5],5)["decode_ok"])

if __name__=="__main__":
    unittest.main()
