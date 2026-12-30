import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from fastapi import FastAPI, Depends, HTTPException
from fastapi.testclient import TestClient
from access import require_registered_user, check_registered_access, validate_image_bytes, MAX_IMAGE_BYTES

class Response:
    def __init__(self, state): self.state = state
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, limit): return json.dumps(self.state).encode()

class AccessTests(unittest.TestCase):
    def test_no_credentials(self):
        app = FastAPI()
        @app.post('/upload', dependencies=[Depends(require_registered_user('https://example.test','public-key'))])
        def upload(): return {'ok': True}
        with patch('access.urlopen') as request:
            response = TestClient(app).post('/upload')
            self.assertEqual(response.status_code, 401)
            request.assert_not_called()

    def test_ready(self):
        with patch('access.urlopen', return_value=Response('ready')) as request:
            check_registered_access('https://example.test','public-key','user-token')
            req = request.call_args.args[0]
            self.assertEqual(req.get_header('Authorization'), 'Bearer user-token')
            self.assertEqual(req.get_header('Apikey'), 'public-key')

    def test_denied_and_pending(self):
        for state in ['denied','password_required',None]:
            with patch('access.urlopen', return_value=Response(state)):
                with self.assertRaises(HTTPException) as raised:
                    check_registered_access('https://example.test','public-key','user-token')
                self.assertEqual(raised.exception.status_code,403)

    def test_invalid_jwt_and_service_error(self):
        for failure, status in [(HTTPError('https://example.test',401,'',{},None),401),(URLError('unavailable'),503)]:
            with patch('access.urlopen', side_effect=failure):
                with self.assertRaises(HTTPException) as raised:
                    check_registered_access('https://example.test','public-key','user-token')
                self.assertEqual(raised.exception.status_code,status)

    def test_images(self):
        validate_image_bytes(b'\xff\xd8\xff' + b'x','jpg')
        validate_image_bytes(b'\x89PNG\r\n\x1a\n' + b'x','png')
        validate_image_bytes(b'RIFF0000WEBP' + b'x','webp')
        for data,extension,status in [(b'html','jpg',400),(b'','png',400),(b'x'*(MAX_IMAGE_BYTES+1),'webp',413)]:
            with self.assertRaises(HTTPException) as raised:
                validate_image_bytes(data,extension)
            self.assertEqual(raised.exception.status_code,status)

if __name__ == '__main__': unittest.main()
