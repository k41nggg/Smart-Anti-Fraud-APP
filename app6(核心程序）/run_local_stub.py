"""Local stub server to test endpoints without external dependencies.
Provides minimal endpoints: /, /api/health, /api/roles, /api/check
This is a fallback so you can test the app without installing FastAPI and uvicorn.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading

PORT = 9300

ROLE_CONFIGS = {
    "elderly": {"name": "老年人", "emoji": "👴"},
    "child": {"name": "儿童（未成年人）", "emoji": "🧒"},
    "adult": {"name": "成年人", "emoji": "👨‍💼"}
}

class Handler(BaseHTTPRequestHandler):
    def _set_headers(self, status=200, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-type', content_type)
        self.end_headers()

    def do_GET(self):
        if self.path == '/' or self.path == '/api/health':
            self._set_headers()
            body = {
                'status': 'healthy',
                'model': 'stub-model',
                'modalities': ['text','image','audio'],
                'roles_count': len(ROLE_CONFIGS)
            }
            self.wfile.write(json.dumps(body, ensure_ascii=False).encode('utf-8'))
            return
        elif self.path == '/api/roles':
            self._set_headers()
            roles = [{'key':k, 'name':v['name'], 'emoji':v['emoji']} for k,v in ROLE_CONFIGS.items()]
            self.wfile.write(json.dumps(roles, ensure_ascii=False).encode('utf-8'))
            return
        else:
            self._set_headers(404)
            self.wfile.write(json.dumps({'error':'Not Found'}).encode('utf-8'))

    def do_POST(self):
        if self.path == '/api/check':
            length = int(self.headers.get('content-length', 0))
            body = self.rfile.read(length).decode('utf-8') if length > 0 else ''
            try:
                data = json.loads(body) if body else {}
            except:
                data = {}

            role = data.get('role', 'adult')
            text = data.get('text', '')

            # Simple heuristic: if text contains 转账 or 骗子, mark high risk
            is_fraud = False
            risk = '低'
            brief = '建议保持警惕'
            if any(word in text for word in ['转账','骗子','公安','银行卡']):
                is_fraud = True
                risk = '高'
                brief = '可能是诈骗，请勿转账并联系家人或警察'

            resp = {
                'success': True,
                'role': role,
                'is_fraud_related': True,
                'sections': {
                    'risk_level': risk,
                    'is_fraud': is_fraud,
                    'brief_reason': brief,
                    'prevention_message': brief,
                    'detailed_analysis': '这是模拟响应，用于本地测试。'
                }
            }
            self._set_headers(200)
            self.wfile.write(json.dumps(resp, ensure_ascii=False).encode('utf-8'))
            return
        else:
            self._set_headers(404)
            self.wfile.write(json.dumps({'error':'Not Found'}).encode('utf-8'))

def run_server():
    server = HTTPServer(('0.0.0.0', PORT), Handler)
    print(f"Stub server running at http://localhost:{PORT}")
    server.serve_forever()

if __name__ == '__main__':
    run_server()
