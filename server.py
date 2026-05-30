#!/usr/bin/env python3
import sqlite3
import json
import os
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime

DB_FILE = 'motorcycle_club.db'
VALID_RIDING_STYLES = {'越野', '公路', '巡航', '街车'}

def validate_riding_style(style):
    return style in VALID_RIDING_STYLES

def validate_positive_km(km):
    try:
        km_val = float(km)
        return km_val > 0
    except (ValueError, TypeError):
        return False

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nickname TEXT NOT NULL,
            motorcycle_brand TEXT NOT NULL,
            riding_years INTEGER NOT NULL,
            riding_style TEXT NOT NULL CHECK(riding_style IN ('越野', '公路', '巡航', '街车'))
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            date TEXT NOT NULL,
            start_location TEXT NOT NULL,
            end_location TEXT NOT NULL,
            total_km REAL NOT NULL CHECK(total_km > 0),
            weather TEXT NOT NULL
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS activity_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            activity_id INTEGER NOT NULL,
            member_id INTEGER NOT NULL,
            FOREIGN KEY (activity_id) REFERENCES activities(id),
            FOREIGN KEY (member_id) REFERENCES members(id)
        )
    ''')
    
    conn.commit()
    conn.close()

class ClubHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory='.', **kwargs)
    
    def send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        
        if path == '/api/members':
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM members')
            members = [{'id': r[0], 'nickname': r[1], 'motorcycle_brand': r[2], 'riding_years': r[3], 'riding_style': r[4]} for r in cursor.fetchall()]
            conn.close()
            self.send_json(members)
        
        elif path == '/api/activities':
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM activities ORDER BY date DESC')
            activities = [{'id': r[0], 'name': r[1], 'date': r[2], 'start_location': r[3], 'end_location': r[4], 'total_km': r[5], 'weather': r[6]} for r in cursor.fetchall()]
            for act in activities:
                cursor.execute('''
                    SELECT m.id, m.nickname FROM members m
                    JOIN activity_members am ON m.id = am.member_id
                    WHERE am.activity_id = ?
                ''', (act['id'],))
                act['members'] = [{'id': r[0], 'nickname': r[1]} for r in cursor.fetchall()]
            conn.close()
            self.send_json(activities)
        
        elif path == '/api/member/stats':
            member_id = query.get('member_id', [None])[0]
            if not member_id:
                self.send_json({'error': 'member_id required'}, 400)
                return
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('''
                SELECT COALESCE(SUM(a.total_km), 0) as total_km
                FROM activities a
                JOIN activity_members am ON a.id = am.activity_id
                WHERE am.member_id = ?
            ''', (member_id,))
            total = cursor.fetchone()[0]
            conn.close()
            self.send_json({'total_km': total})
        
        elif path == '/api/member/activities':
            member_id = query.get('member_id', [None])[0]
            if not member_id:
                self.send_json({'error': 'member_id required'}, 400)
                return
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('''
                SELECT a.id, a.name, a.date, a.start_location, a.end_location, a.total_km, a.weather
                FROM activities a
                JOIN activity_members am ON a.id = am.activity_id
                WHERE am.member_id = ?
                ORDER BY a.date DESC
            ''', (member_id,))
            activities = [{'id': r[0], 'name': r[1], 'date': r[2], 'start_location': r[3], 'end_location': r[4], 'total_km': r[5], 'weather': r[6]} for r in cursor.fetchall()]
            conn.close()
            self.send_json(activities)
        
        elif path == '/api/ranking/yearly':
            year = query.get('year', [str(datetime.now().year)])[0]
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('''
                SELECT m.id, m.nickname, COALESCE(SUM(a.total_km), 0) as total_km
                FROM members m
                LEFT JOIN activity_members am ON m.id = am.member_id
                LEFT JOIN activities a ON am.activity_id = a.id AND strftime('%Y', a.date) = ?
                GROUP BY m.id, m.nickname
                ORDER BY total_km DESC
            ''', (year,))
            ranking = [{'id': r[0], 'nickname': r[1], 'total_km': r[2]} for r in cursor.fetchall()]
            conn.close()
            self.send_json(ranking)
        
        else:
            super().do_GET()
    
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length).decode('utf-8')
        data = json.loads(body) if body else {}
        
        if path == '/api/members':
            if not validate_riding_style(data.get('riding_style', '')):
                self.send_json({'error': '骑行风格必须是：越野、公路、巡航、街车之一'}, 400)
                return
            try:
                conn = sqlite3.connect(DB_FILE)
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO members (nickname, motorcycle_brand, riding_years, riding_style)
                    VALUES (?, ?, ?, ?)
                ''', (data['nickname'], data['motorcycle_brand'], data['riding_years'], data['riding_style']))
                conn.commit()
                member_id = cursor.lastrowid
                conn.close()
                self.send_json({'id': member_id, 'message': 'Member added successfully'})
            except sqlite3.IntegrityError as e:
                conn.close()
                self.send_json({'error': f'数据校验失败: {str(e)}'}, 400)
        
        elif path == '/api/activities':
            if not validate_positive_km(data.get('total_km')):
                self.send_json({'error': '总公里数必须是大于0的数字'}, 400)
                return
            member_ids = data.get('member_ids', [])
            if not isinstance(member_ids, list) or len(member_ids) == 0:
                self.send_json({'error': '请选择至少一个参与成员'}, 400)
                return
            try:
                conn = sqlite3.connect(DB_FILE)
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO activities (name, date, start_location, end_location, total_km, weather)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (data['name'], data['date'], data['start_location'], data['end_location'], float(data['total_km']), data['weather']))
                activity_id = cursor.lastrowid
                for member_id in member_ids:
                    cursor.execute('INSERT INTO activity_members (activity_id, member_id) VALUES (?, ?)', (activity_id, int(member_id)))
                conn.commit()
                conn.close()
                self.send_json({'id': activity_id, 'message': 'Activity added successfully'})
            except sqlite3.IntegrityError as e:
                conn.close()
                self.send_json({'error': f'数据校验失败: {str(e)}'}, 400)
        
        else:
            self.send_json({'error': 'Not found'}, 404)
    
    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        if path.startswith('/api/members/'):
            member_id = path.split('/')[-1]
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('DELETE FROM activity_members WHERE member_id = ?', (member_id,))
            cursor.execute('DELETE FROM members WHERE id = ?', (member_id,))
            conn.commit()
            conn.close()
            self.send_json({'message': 'Member deleted successfully'})
        
        elif path.startswith('/api/activities/'):
            activity_id = path.split('/')[-1]
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute('DELETE FROM activity_members WHERE activity_id = ?', (activity_id,))
            cursor.execute('DELETE FROM activities WHERE id = ?', (activity_id,))
            conn.commit()
            conn.close()
            self.send_json({'message': 'Activity deleted successfully'})
        
        else:
            self.send_json({'error': 'Not found'}, 404)

if __name__ == '__main__':
    init_db()
    port = 6800
    print(f'Server running at http://localhost:{port}')
    HTTPServer(('localhost', port), ClubHandler).serve_forever()
