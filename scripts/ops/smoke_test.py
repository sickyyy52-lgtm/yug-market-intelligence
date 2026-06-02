#!/usr/bin/env python3
"""Yug pre-launch smoke test - verifies all critical API endpoints.

Runs a complete end-to-end flow against a live API URL using immediate signup
and token issuance.

Usage:
  python scripts/ops/smoke_test.py \
    --api-url https://api.yug.arthaura.in/api/v1 \
    --test-email smoke@arthaura.in \
    --test-password SmokePass123 \
    --admin-token <admin_jwt>

The script exits 0 on success, 1 on any failure.
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

PASS = '[PASS]'
FAIL = '[FAIL]'

_failures: list[str] = []


def check(name: str, condition: bool, detail: str = '') -> None:
    if condition:
        print(f'  {PASS} {name}')
    else:
        print(f"  {FAIL} {name}{': ' + detail if detail else ''}")
        _failures.append(name)


def section(title: str) -> None:
    print(f'\n{title}')
    print('-' * len(title))


def run_smoke(api_url: str, test_email: str, test_password: str, admin_token: str) -> None:
    client = httpx.Client(base_url=api_url, timeout=15.0)
    admin_headers = {'Authorization': f'Bearer {admin_token}'}

    section('1. Health')
    r = client.get('/../../health')
    check('GET /health returns 200', r.status_code == 200)
    check('health.status == ok', r.json().get('status') == 'ok')

    section('2. Security Headers')
    r = client.get('/../../health')
    check('X-Content-Type-Options: nosniff', r.headers.get('x-content-type-options') == 'nosniff')
    check('X-Frame-Options: DENY', r.headers.get('x-frame-options') == 'DENY')
    check('Content-Security-Policy present', 'content-security-policy' in r.headers)
    check('Docs hidden in production', _docs_hidden(client))

    section('3. Admin Health')
    r = client.get('/admin/health/deep', headers=admin_headers)
    check('GET /admin/health/deep returns 200', r.status_code == 200)
    check('Redis ok', r.json().get('checks', {}).get('redis') == 'ok')

    section('4. Auth Flow')
    r = client.post(
        '/auth/signup',
        json={
            'full_name': 'Smoke Test',
            'email': test_email,
            'phone_number': '+91 99999 99999',
            'password': test_password,
        },
    )
    check('POST /auth/signup returns 200', r.status_code == 200)
    check('access_token in response', 'access_token' in r.json())
    check('refresh_token in response', 'refresh_token' in r.json())
    access_token = r.json()['access_token']
    refresh_token = r.json()['refresh_token']
    user_headers = {'Authorization': f'Bearer {access_token}'}

    section('5. Signal Endpoint')
    r = client.get('/signal/NIFTY_INDEX', headers=user_headers)
    check('GET /signal/NIFTY_INDEX returns 200 or 503', r.status_code in (200, 503))
    if r.status_code == 200:
        data = r.json()
        check('signal_state present', 'signal_state' in data)
        check('signal_state is valid', data.get('signal_state') in ('BULLISH', 'BEARISH', 'NEUTRAL', 'STAND_ASIDE'))

    section('6. Token Refresh')
    r = client.post('/auth/refresh', json={'refresh_token': refresh_token})
    check('POST /auth/refresh returns 200', r.status_code == 200)
    check('New access_token issued', 'access_token' in r.json())
    new_access = r.json()['access_token']
    new_refresh = r.json()['refresh_token']

    section('7. Logout & Token Revocation')
    r = client.post(
        '/auth/logout',
        json={'refresh_token': new_refresh},
        headers={'Authorization': f'Bearer {new_access}'},
    )
    check('POST /auth/logout returns 204', r.status_code == 204)
    r = client.get('/signal/NIFTY_INDEX', headers={'Authorization': f'Bearer {new_access}'})
    check('Revoked token rejected (401)', r.status_code == 401)

    section('8. Input Validation')
    r = client.post('/auth/signup', json={'email': 'not-an-email', 'password': test_password})
    check('Invalid email -> 422', r.status_code == 422)
    r = client.post('/auth/signup', json={'email': 'x@x.com'})
    check('Missing password field -> 422', r.status_code == 422)
    r = client.get('/signal/INVALID_MARKET', headers=admin_headers)
    check('Invalid market -> 400', r.status_code == 400)

    section('9. Push / VAPID')
    r = client.get('/push/vapid-public-key')
    check('GET /push/vapid-public-key returns 200', r.status_code == 200)
    check('publicKey field present', 'publicKey' in r.json())

    client.close()


def _docs_hidden(client: httpx.Client) -> bool:
    try:
        r = client.get('/../../docs')
        return r.status_code in (404, 403)
    except Exception:
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description='Yug pre-launch smoke test')
    parser.add_argument('--api-url', default='http://localhost:8000/api/v1')
    parser.add_argument('--test-email', default='smoke-test@arthaura.in')
    parser.add_argument('--test-password', default='SmokePass123')
    parser.add_argument('--admin-token', required=True)
    args = parser.parse_args()

    print(f'\nYug Smoke Test -> {args.api_url}')
    print('=' * 50)

    start = time.time()
    run_smoke(args.api_url, args.test_email, args.test_password, args.admin_token)
    elapsed = time.time() - start

    print(f"\n{'=' * 50}")
    if _failures:
        print(f'FAILED - {len(_failures)} check(s) failed in {elapsed:.1f}s:')
        for failure in _failures:
            print(f'  - {failure}')
        sys.exit(1)

    print(f'ALL CHECKS PASSED in {elapsed:.1f}s')
    sys.exit(0)


if __name__ == '__main__':
    main()
