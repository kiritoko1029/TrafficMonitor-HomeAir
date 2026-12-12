import ctypes
import json
import logging
import math
import os
import re
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

import requests
from mijiaAPI import APIError, LoginError, mijiaAPI

logging.disable(logging.CRITICAL)

BASE = Path(os.environ['LOCALAPPDATA']) / 'TrafficMonitor' / 'HomeAir'
PROFILE = BASE / 'profile.bin'
SNAPSHOT = BASE / 'readings.txt'
METRICS = {'temp': '温度', 'co2': 'CO₂', 'rh': '湿度', 'pm': 'PM2.5'}
PROPERTIES = {
    'temperature': 'temp', 'ambient-temperature': 'temp', 'indoor-temperature': 'temp',
    'relative-humidity': 'rh', 'humidity': 'rh', 'indoor-humidity': 'rh',
    'co2-density': 'co2', 'co2-concentration': 'co2', 'carbon-dioxide-density': 'co2',
    'carbon-dioxide-concentration': 'co2', 'co2': 'co2',
    'pm2.5-density': 'pm', 'pm25-density': 'pm', 'pm2-5-density': 'pm',
}
REGIONS = {'中国大陆': 'cn', '新加坡 / 亚洲': 'sg', '欧洲': 'de', '美国': 'us', '印度': 'i2', '俄罗斯': 'ru'}
INTERVALS = (30, 60, 120, 300)
SESSION_FIELDS = ('ua', 'ssecurity', 'cUserId', 'serviceToken', 'deviceId')


class Blob(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('data', ctypes.c_void_p)]


def protect(data, decrypt=False):
    memory = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(memory))
    result = Blob()
    crypto = ctypes.windll.crypt32
    transform = crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        ctypes.memset(result.data, 0, result.length)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))
        ctypes.memset(memory, 0, len(data))


def replace_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(data)
    try:
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def save_profile(client, choices, interval):
    session = {key: client.auth_data[key] for key in SESSION_FIELDS}
    data = dict(session=session, region=client.region, choices=choices, interval=interval)
    replace_file(PROFILE, protect(json.dumps(data).encode()))


def load_profile():
    data = json.loads(protect(PROFILE.read_bytes(), decrypt=True))
    if data['interval'] not in INTERVALS or not data['choices']:
        raise ValueError('invalid profile')
    return Cloud(data['region'], data['session']), data['choices'], data['interval']


def publish(values, summary, interval):
    lines = [str(int(time.time()) + interval + 45)]
    lines.extend(values.get(key, '--') for key in METRICS)
    lines.append(summary)
    replace_file(SNAPSHOT, '\n'.join(lines).encode('utf-16-le'))


class TimedTransport(requests.adapters.HTTPAdapter):
    def send(self, request, **options):
        if options.get('timeout') is None:
            options['timeout'] = (6, 14)
        return super().send(request, **options)


class Cloud(mijiaAPI):
    allowed = frozenset(('/v2/homeroom/gethome_merged', '/home/home_device_list',
                         '/v2/home/device_list_page', '/miotspec/prop/get'))

    def __init__(self, region, session=None):
        if region not in REGIONS.values():
            raise ValueError('invalid region')
        super().__init__(str(BASE / uuid.uuid4().hex))
        self.region = region
        self.locale = 'zh_CN'
        self.service_login_url = self.service_login_url.split('&_locale=')[0] + '&_locale=zh_CN'
        if region != 'cn':
            self.api_base_url = f'https://{region}.api.io.mi.com/app'
        if session:
            self.auth_data = {key: session[key] for key in SESSION_FIELDS}
            self._init_session()

    def _init_session(self):
        super()._init_session()
        self.session.mount('https://', TimedTransport())
        self.session.hooks['response'].append(self._check_response)

    @staticmethod
    def _check_response(response, **kwargs):
        if response.status_code == 401:
            raise LoginError(401, 'expired')
        if response.is_redirect:
            raise requests.HTTPError('redirect')
        response.raise_for_status()

    def _save_auth_data(self):
        pass

    def _request(self, uri, data, refresh_token=False):
        if uri not in self.allowed:
            raise PermissionError('read-only')
        return super()._request(uri, data, refresh_token=False)

    def authorize(self, show_code):
        login = self._get_qr_login_data()
        for key in ('lp', 'loginUrl'):
            location = urlsplit(login[key])
            if location.scheme != 'https' or not (location.hostname or '').endswith(('.xiaomi.com', '.mi.com')):
                raise LoginError(-1, 'unexpected login host')
        show_code(login['loginUrl'])
        self._complete_qr_login(login)
        self.auth_data = {key: self.auth_data[key] for key in SESSION_FIELDS}
        return self

    def inventory(self):
        devices = {}
        failures = 0
        try:
            homes = self.get_homes_list()
        except (KeyError, APIError):
            homes = []
            failures += 1
        for home in homes:
            rooms = {str(room.get('id')): room.get('name', '') for room in home.get('roomlist') or []}
            try:
                for device in self.get_devices_list(home['id']):
                    room = rooms.get(str(device.get('room_id')), device.get('room_name'))
                    device['place'] = ' · '.join(filter(None, (home.get('name'), room)))
                    devices[str(device['did'])] = device
            except (KeyError, APIError, requests.RequestException):
                failures += 1
        try:
            page = self._request('/v2/home/device_list_page', {
                'get_split_device': True, 'support_smart_home': True, 'limit': 200})
            for device in page.get('list') or []:
                devices.setdefault(str(device['did']), device)
        except (KeyError, APIError, requests.RequestException):
            if not devices:
                raise
            failures += 1
        return list(devices.values()), failures


def short_type(item):
    parts = str(item.get('type', '')).lower().split(':')
    return parts[3] if len(parts) > 3 else ''


def channels(spec):
    found = []
    for service in spec.get('services', []):
        group = short_type(service)
        for prop in service.get('properties') or []:
            key = PROPERTIES.get(short_type(prop))
            if not key or 'read' not in (prop.get('access') or []):
                continue
            unit = (prop.get('unit') or '').lower()
            if key == 'co2' and unit not in ('', 'none', 'ppm'):
                continue
            if key == 'temp' and unit not in ('', 'none', 'celsius', 'fahrenheit', '°c', '°f'):
                continue
            if key == 'pm' and unit not in ('', 'none', 'μg/m3', 'ug/m3', 'μg/m³', 'microgram-per-cubic-meter'):
                continue
            found.append(dict(key=key, siid=int(service['iid']), piid=int(prop['iid']),
                              group=group, unit=unit))
    return found


@lru_cache(maxsize=512)
def lookup(urn, model):
    if not urn.startswith('urn:miot-spec-v2:device:'):
        if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,128}', model):
            return []
        response = requests.get('https://miot-spec.org/internal/urn-by-model-version',
                                params={'model': model, 'version': 0}, timeout=8)
        response.raise_for_status()
        urn = response.json()['urn']
    response = requests.get('https://miot-spec.org/miot-spec-v2/instance', params={'type': urn}, timeout=8)
    response.raise_for_status()
    spec = response.json()
    if not spec.get('services'):
        raise ValueError('missing spec')
    return channels(spec)


def discover(client, progress):
    devices, failures = client.inventory()
    groups = {}
    for device in devices:
        model = device.get('model') or ''
        urn = device.get('spec_type') or ''
        if model or urn:
            groups.setdefault((urn, model), []).append(device)
    results = {key: [] for key in METRICS}
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(lookup, *group): members for group, members in groups.items()}
        for count, task in enumerate(as_completed(tasks), 1):
            progress(f'正在匹配传感器规格   {count} / {len(tasks)}')
            try:
                options = task.result()
            except (ValueError, TypeError, KeyError, requests.RequestException):
                failures += 1
                continue
            for device in tasks[task]:
                label = ' / '.join(str(part) for part in (device.get('place'), device.get('name'),
                                                          device.get('model')) if part)
                label = ' '.join(label.split())[:112]
                for option in options:
                    key = option['key']
                    suffix = ''
                    if sum(other['key'] == key for other in options) > 1:
                        suffix = f" · {option['group']} {option['siid']}.{option['piid']}"
                    results[key].append(dict(option, did=str(device['did']), label=label + suffix))
    for items in results.values():
        items.sort(key=lambda item: (item['group'] != 'environment', item['label'], item['did']))
    return results, len(devices), failures


def identity(item):
    return str(item['did']), int(item['siid']), int(item['piid'])


def format_reading(item, result, now):
    if not result:
        return '--', '没有返回该属性'
    if str(result.get('code', 0)) != '0':
        code = str(result['code'])
        return '--', '未读到数据' + (f' ({code})' if re.fullmatch(r'-?\d{1,12}', code) else '')
    if isinstance(result.get('value'), bool):
        return '--', '无效读数'
    try:
        number = float(result['value'])
        stamp = float(result.get('updateTime') or 0)
    except (KeyError, TypeError, ValueError):
        return '--', '未上报数值'
    if stamp > 1e11:
        stamp /= 1000
    if not math.isfinite(stamp) or stamp < 0 or stamp > now + 300:
        stamp = 0
    key = item['key']
    if key == 'temp' and item.get('unit') in ('fahrenheit', '°f'):
        number = (number - 32) / 1.8
    bounds = {'temp': (-80, 100), 'rh': (0, 100), 'co2': (1, 100000), 'pm': (0, 9999)}
    low, high = bounds[key]
    if not low <= number <= high:
        return '--', '读数超出范围'
    text = {'temp': f'{number:.1f}℃', 'rh': f'{number:.0f}%',
            'co2': f'{number:.0f}ppm', 'pm': f'{number:.0f}μg/m³'}[key]
    if not stamp:
        return text, '未提供上报时间'
    if now - stamp >= 6 * 3600:
        return '--', '超过 6 小时未更新'
    if now - stamp >= 1800:
        text += '*'
    return text, time.strftime('%H:%M', time.localtime(stamp)) + ' 上报'


def poll(client, choices):
    params = [{field: choice[field] for field in ('did', 'siid', 'piid')} for choice in choices.values()]
    result = client.get_devices_prop(params)
    if isinstance(result, dict):
        result = [result]
    mapped = {identity(row): row for row in result if all(field in row for field in ('did', 'siid', 'piid'))}
    now = time.time()
    values, details = {}, []
    for key, item in choices.items():
        values[key], status = format_reading(item, mapped.get(identity(item)), now)
        details.append(f'{METRICS[key]}  {values[key]}  ·  {status}')
    summary = time.strftime('米家环境  ·  %H:%M:%S 查询', time.localtime(now))
    if any(value.endswith('*') for value in values.values()):
        summary += '   * 超过 30 分钟未更新'
    return values, '\n'.join([summary, *details])


def failure_message(error):
    if isinstance(error, LoginError):
        return '登录已失效或扫码超时，请重新扫码。'
    if isinstance(error, requests.RequestException):
        return '网络或米家服务暂不可用，请稍后重试。'
    if isinstance(error, APIError):
        code = re.match(r'code: (-?\d{1,12}),', str(error))
        return '米家请求失败' + (f'（{code[1]}）' if code else '') + '，请检查地区或重新登录。'
    return '未能读取米家数据，请检查网络、地区和登录状态。'
