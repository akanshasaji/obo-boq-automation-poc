"""Server-only Supabase REST adapter. Never import this in browser-side code.

Uses Python standard library; no extra runtime dependency. Requires a private
Storage bucket and the SQL schema in supabase/setup.sql.
"""
from __future__ import annotations
import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote


def _setting(name, default=None):
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        return st.secrets.get(name, default)
    except Exception:
        return default


class SupabaseStorage:
    def __init__(self):
        self.url = str(_setting('SUPABASE_URL', '')).rstrip('/')
        self.key = _setting('SUPABASE_SECRET_KEY') or _setting('SUPABASE_SERVICE_ROLE_KEY')
        self.bucket = str(_setting('SUPABASE_BUCKET', 'obo-projects'))
        if not self.url.startswith('https://') or not self.key:
            raise RuntimeError('Supabase URL or server-side secret key is missing')

    def _request(self, method, path, data=None, content_type='application/json', extra=None, raw=False):
        headers = {'apikey': self.key, 'Authorization': f'Bearer {self.key}'}
        if content_type:
            headers['Content-Type'] = content_type
        if extra:
            headers.update(extra)
        req = Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=40) as response:
                body = response.read()
                return body if raw else (json.loads(body) if body and 'json' in response.headers.get('Content-Type', '') else body)
        except HTTPError as exc:
            # Do not print response bodies: they can contain sensitive data.
            raise RuntimeError(f'Supabase request failed (HTTP {exc.code}, operation {method})') from exc
        except URLError as exc:
            raise RuntimeError('Could not reach Supabase') from exc

    @staticmethod
    def _json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')

    def insert_project(self, metadata):
        self._request('POST', '/rest/v1/obo_projects', self._json(metadata), extra={'Prefer': 'return=minimal'})

    def get_project(self, project_id):
        data = self._request('GET', '/rest/v1/obo_projects?id=eq.' + quote(project_id, safe='') + '&select=*')
        if not data:
            raise FileNotFoundError('Project not found')
        return data[0]

    def list_projects(self):
        return self._request('GET', '/rest/v1/obo_projects?select=*&order=created_at.desc&limit=1000')

    def update_project(self, project_id, fields):
        self._request('PATCH', '/rest/v1/obo_projects?id=eq.' + quote(project_id, safe=''),
                      self._json(fields), extra={'Prefer': 'return=minimal'})

    def save_review(self, project_id, revision, rows, reviewed, approved):
        result = self._request('POST', '/rest/v1/rpc/obo_save_review',
            self._json({'p_id': project_id, 'p_expected_revision': revision,
                        'p_rows': rows, 'p_reviewed': reviewed, 'p_approved': approved}))
        if result is None:
            raise RuntimeError('Could not save review')
        return int(result)

    def put(self, object_name, content, content_type='application/octet-stream'):
        path = '/storage/v1/object/' + quote(self.bucket, safe='') + '/' + quote(object_name, safe='/')
        self._request('POST', path, content, content_type,
                      {'x-upsert': 'true'})

    def get_bytes(self, object_name):
        path = '/storage/v1/object/' + quote(self.bucket, safe='') + '/' + quote(object_name, safe='/')
        return self._request('GET', path, content_type=None, raw=True)

    def list_objects(self, prefix):
        # Storage API listing is paginated; use recursion for project subfolders.
        found = []
        def walk(folder):
            offset = 0
            while True:
                entries = self._request('POST', '/storage/v1/object/list/' + quote(self.bucket, safe=''),
                    self._json({'prefix': folder, 'limit': 100, 'offset': offset}))
                for entry in entries:
                    name = entry['name']
                    full = folder.rstrip('/') + '/' + name if folder else name
                    if entry.get('id') is None:
                        walk(full)
                    else:
                        found.append(full)
                if len(entries) < 100:
                    break
                offset += 100
        walk(prefix.rstrip('/'))
        return found

    def delete_objects(self, names):
        for start in range(0, len(names), 100):
            self._request('DELETE', '/storage/v1/object/' + quote(self.bucket, safe=''),
                          self._json({'prefixes': names[start:start + 100]}))

    def delete_project(self, project_id):
        # Database row deletion is last; retry is possible if object removal fails.
        objects = self.list_objects(project_id)
        if objects:
            self.delete_objects(objects)
        self._request('DELETE', '/rest/v1/obo_projects?id=eq.' + quote(project_id, safe=''))
