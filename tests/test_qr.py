import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pentad_tools.engine import pentad_qr as qr
from pentad_tools.cli import qr_argv



def fake_matrix(n=21):
    return ['1' * n for _ in range(n)]


def fixed_request(**changes):
    return dict(operation='preview', matrix=fake_matrix(), foreground='123A59', background='E8F7FF', shape='rounded', **changes)


class MatrixTests(unittest.TestCase):
    def test_native_encoder_text_only_in_stdin(self):
        payload = '-leading dash and Unicode Привіт\nnext'
        matrix = fake_matrix()
        output = ('\n'.join(''.join('##' if c == '1' else '  ' for c in row) for row in matrix) + '\n').encode()
        runner = mock.Mock(return_value=(0, output, b''))
        self.assertEqual(qr.encode_matrix(payload, runner), matrix)
        runner.assert_called_once_with(['qrencode', '-t', 'ASCII', '-m', '0', '-s', '1', '-o', '-'], None, 4, stdin=payload.encode(), max_output=qr.MAX_MODULES * (2 * qr.MAX_MODULES + 2))
        for invalid in ['', ' ', '\0', 'x' * 4097, None]:
            with self.subTest(invalid=type(invalid)), self.assertRaises(ValueError):
                qr.encode_matrix(invalid, runner)
        self.assertEqual(runner.call_count, 1)

    def test_rejects_malformed_or_oversized_matrix(self):
        for value in [None, [], ['0' * 21] * 20, ['x' * 21] * 21, ['1' * 181] * 181]:
            self.assertFalse(qr.matrix_valid(value))
        for data in [b'garbage', b'##'*100000, (b'??'*21 + b'\n')*21]:
            with self.assertRaises(ValueError):
                qr.encode_matrix('fixture', mock.Mock(return_value=(0, data, b'')))

    def test_function_patterns_are_square_for_all_styles(self):
        matrix = [list('1' * 45) for _ in range(45)]
        pattern = ('11111', '10001', '10101', '10001', '11111')
        for i, row in enumerate(pattern):
            matrix[20+i][20:25] = row
        matrix = [''.join(row) for row in matrix]
        for shape, kind in [('rounded', 2), ('dots', 3)]:
            cells = qr.geometry(matrix, shape)
            self.assertEqual(cells[0][0], 1)
            self.assertEqual(cells[0][44], 1)
            self.assertEqual(cells[44][0], 1)
            self.assertEqual(cells[6][30], 1)
            self.assertEqual(cells[30][6], 1)
            self.assertEqual(cells[0][34], 1)  # version information
            self.assertEqual(cells[22][22], 1)  # alignment centre
            self.assertEqual(cells[30][30], kind)
            self.assertEqual(cells[21][21], 0)

    def test_preview_uses_cached_matrix_and_owns_no_payload(self):
        runner = mock.Mock(side_effect=AssertionError('unexpected encode'))
        request = fixed_request()
        response = qr.handle(request, runner)
        self.assertEqual(response['matrix'], request['matrix'])
        self.assertTrue(response['svg'].startswith('<svg '))
        self.assertIn('translate(4,4)', response['svg'])
        self.assertIn('rx=".22"', response['svg'])
        self.assertNotIn('text', response)
        runner.assert_not_called()

    def test_palette_and_shape_rejects_unsafe_values(self):
        for fg,bg in [('FFFFFF','000000'),('EEEEEE','FFFFFF'),('00000000','FFFFFF'),('--help','FFFFFF')]:
            with self.assertRaises(ValueError): qr.palette(fg,bg)
        with self.assertRaises(ValueError): qr.geometry(fake_matrix(),'injected')


class OutputTests(unittest.TestCase):
    def test_png_svg_save_without_reencoding_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'QR illustration.png'
            request = fixed_request()
            request.update(operation='save', output=str(path), format='PNG', shape='dots')
            runner=mock.Mock(side_effect=AssertionError('unexpected encode'))
            self.assertEqual(qr.handle(request, runner), {'ok':True})
            previous = path.read_bytes()
            self.assertEqual(previous[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(struct.unpack('>II',previous[16:24]), (232,232))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with mock.patch.object(qr.os, 'replace', side_effect=OSError('synthetic failure')):
                with self.assertRaises(OSError): qr.handle(request, runner)
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(Path(directory).iterdir()),[path])
            with self.assertRaises(ValueError): qr.handle(dict(request, format='SVG'),runner)
            svg = Path(directory)/'qr.svg'
            self.assertEqual(qr.handle(dict(request,format='SVG',output=str(svg)),runner),{'ok':True})
            self.assertIn('<circle ',svg.read_text())
            runner.assert_not_called()

    @unittest.skipUnless(shutil.which('qrencode') and shutil.which('zbarimg'), 'native encoder and decoder unavailable')
    def test_real_native_encode_and_all_png_styles(self):
        text='-Привіт fixture https://example.com'
        base={'operation':'preview','text':text,'foreground':'123A59','background':'E8F7FF','shape':'square'}
        p=subprocess.run(qr_argv(), input=json.dumps(base).encode(),capture_output=True,timeout=10,check=True)
        result=json.loads(p.stdout)
        self.assertTrue(result['ok'])
        with tempfile.TemporaryDirectory() as directory:
            for shape in qr.SHAPES:
                path=Path(directory)/(shape+'.png')
                request=dict(base,operation='save',matrix=result['matrix'],shape=shape,format='PNG',output=str(path))
                p=subprocess.run(qr_argv(),input=json.dumps(request).encode(),capture_output=True,timeout=10,check=True)
                self.assertEqual(json.loads(p.stdout),{'ok':True})
                decoded=subprocess.run(['zbarimg','--quiet','--raw',str(path)],capture_output=True,timeout=10,check=True)
                self.assertEqual(decoded.stdout.rstrip(b'\n'),text.encode())

class FrameTests(unittest.TestCase):
    def test_frame_is_outside_original_quiet_zone_and_dimensions_are_bounded(self):
        n=21; fg,bg=qr.palette('123A59','E8F7FF')
        self.assertEqual(qr.frame_layout(n,'none'),(29,4,[]))
        for frame in ('outline','corners'):
            side,offset,rects=qr.frame_layout(n,frame)
            self.assertEqual((side,offset),(35,7))
            for scale in qr.PNG_SCALES:
                for y in range(3*scale,(side-3)*scale):
                    row=qr.frame_row(y,side*scale,rects,fg,bg,scale)
                    self.assertEqual(row[3*scale*3:(side-3)*scale*3], bg*((side-6)*scale))
                png=qr.png_image(qr.geometry(fake_matrix(),'dots'),fg,bg,frame,scale)
                self.assertEqual(struct.unpack('>II',png[16:24]), (side*scale,side*scale))
        self.assertEqual(qr.frame_layout(177,'outline')[:2],(191,7))
        for invalid in [True, 8.0, 0, 32, '16']:
            with self.assertRaises(ValueError):qr.png_image(qr.geometry(fake_matrix(),'square'),fg,bg,'outline',invalid)
        with self.assertRaises(ValueError):qr.frame_layout(n,'unknown')

    def test_frame_and_resolution_save_reuse_cached_matrix(self):
        request=fixed_request();request['frame']='outline';runner=mock.Mock(side_effect=AssertionError('unexpected encode'))
        result=qr.handle(request,runner)
        self.assertEqual(result['frame'],'outline')
        self.assertIn('translate(7,7)',result['svg'])
        self.assertIn('viewBox="0 0 35 35"',result['svg'])
        with tempfile.TemporaryDirectory() as directory:
            png=Path(directory)/'framed.png';req=dict(request,operation='save',format='PNG',output=str(png),scale=16)
            self.assertEqual(qr.handle(req,runner),{'ok':True})
            self.assertEqual(struct.unpack('>II',png.read_bytes()[16:24]),(560,560))
            svg=Path(directory)/'framed.svg';self.assertEqual(qr.handle(dict(req,format='SVG',output=str(svg)),runner),{'ok':True})
            self.assertEqual(svg.read_text(),result['svg'])
            with self.assertRaises(ValueError): qr.handle(dict(req,frame='injected'),runner)
        runner.assert_not_called()


class ThemeTests(unittest.TestCase):
    @staticmethod
    def finder_matrix():
        n=21; rows=[list('1'*n) for _ in range(n)]
        finder=('1111111','1000001','1011101','1011101','1011101','1000001','1111111')
        for x,y in ((0,0),(n-7,0),(0,n-7)):
            for i,row in enumerate(finder):rows[y+i][x:x+7]=row
        return [''.join(row) for row in rows]

    def test_gradient_and_eye_geometry_share_bounded_palette_and_exact_nonfinder_bits(self):
        fg,bg=qr.palette('123A59','E8F7FF');m=self.finder_matrix()
        inks=qr.gradient_inks(fg,bg,'0B4B50');self.assertEqual(len(inks),32);self.assertEqual(inks[0],fg);self.assertEqual(inks[-1],bytes.fromhex('0B4B50'))
        for ink in inks:qr.palette(ink.hex(),bg.hex())
        prev=qr.geometry(m,'rounded');n=len(m)
        for eye in qr.EYES:
            cells,colors,rects=qr.styled_geometry(m,'rounded',fg,bg,'0B4B50',eye,'0B2B4D','26538A')
            self.assertEqual(colors,inks);self.assertEqual(len(rects),9)
            for y in range(n):
                for x in range(n):
                    if (y<7 and (x<7 or x>=n-7)) or (x<7 and y>=n-7):self.assertEqual(cells[y][x],0)
                    else:self.assertEqual(cells[y][x]%4,prev[y][x])
            self.assertEqual(rects[0][-1],bytes.fromhex('0B2B4D'));self.assertEqual(rects[2][-1],bytes.fromhex('26538A'))
            svg=qr.svg_image(cells,fg,bg,'outline',colors,rects)
            self.assertIn('#0b2b4d',svg);self.assertIn('#26538a',svg);self.assertIn('translate(7,7)',svg)
            self.assertEqual(struct.unpack('>II',qr.png_image(cells,fg,bg,'outline',16,colors,rects)[16:24]),(560,560))
        with self.assertRaises(ValueError):qr.styled_geometry(fake_matrix(),'square',fg,bg,None,'ring')
        for field in ['FFFFFF','00000000','injection']:
            with self.assertRaises(ValueError):qr.styled_geometry(m,'square',fg,bg,field)
            with self.assertRaises(ValueError):qr.styled_geometry(m,'square',fg,bg,None,'square',field)

    def test_template_preview_save_stays_on_cached_matrix_and_optimized_tiles_exact(self):
        fg,bg=qr.palette('123A59','E8F7FF');m=self.finder_matrix();runner=mock.Mock(side_effect=AssertionError('unexpected encode'))
        req=dict(operation='preview',matrix=m,foreground='123A59',background='E8F7FF',gradient='0B4B50',eye='ring',eyeOuter='0B2B4D',eyeCenter='26538A',shape='dots',frame='corners')
        result=qr.handle(req,runner);self.assertEqual(result['eye'],'ring');self.assertTrue(result['gradient']);self.assertEqual(result['matrix'],m)
        with tempfile.TemporaryDirectory() as d:
            png=Path(d)/'theme.png';svg=Path(d)/'theme.svg'
            self.assertEqual(qr.handle(dict(req,operation='save',format='PNG',output=str(png),scale=16),runner),{'ok':True})
            self.assertEqual(qr.handle(dict(req,operation='save',format='SVG',output=str(svg)),runner),{'ok':True})
            self.assertEqual(svg.read_text(),result['svg'])
        inks=qr.gradient_inks(fg,bg,'0B4B50')
        for scale in qr.PNG_SCALES:
            reference=[qr.tile(kind,ink,bg,scale) for ink in inks for kind in range(4)]
            self.assertEqual(qr.colored_tiles(inks,bg,scale),reference)
        runner.assert_not_called()


class ProtocolTests(unittest.TestCase):
    def test_bad_version_and_oversized_or_invalid_requests(self):
        request = json.dumps(fixed_request()).encode()
        for argv, data in [(qr_argv()[:-1] + ['2'], request),
                           (qr_argv(), b'{' + b'x' * 65536),
                           (qr_argv(), b'[' * 5000 + b']' * 5000),
                           (qr_argv(), b'not-json')]:
            with self.subTest(data=len(data), argv=argv[-1]):
                result = subprocess.run(argv, input=data, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, b'')
                self.assertEqual(json.loads(result.stdout), {'ok': False, 'reason': 'invalid'})

    def test_missing_encoder_and_cached_matrix_work_without_encoder(self):
        import os
        env = dict(os.environ, PATH='')
        request = fixed_request(); request.pop('matrix'); request['text'] = 'private fixture'
        result = subprocess.run(qr_argv(), input=json.dumps(request).encode(), env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {'ok': False, 'reason': 'unavailable'})
        self.assertNotIn(b'private fixture', result.stdout + result.stderr)
        result = subprocess.run(qr_argv(), input=json.dumps(fixed_request()).encode(),env=env,capture_output=True,timeout=5)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(json.loads(result.stdout)['ok'])


if __name__ == '__main__':
    unittest.main()
