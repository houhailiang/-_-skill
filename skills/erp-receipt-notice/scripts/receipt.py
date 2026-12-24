import argparse
import hashlib
import json
import mimetypes
import os
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import requests

from erp_login import ERP
from auth import alpha_headers


PAGE = 'XSShouKuanTZ'
ZONE = timezone(timedelta(hours=8))
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.gif'}
BANKS = {'微信': '微信(25.08.12)', '支付宝': '支付宝(25.08.12)'}
SAVE_FLAGS = dict(is_error='false', higher_edit='false', max_edit='false')
SEARCH = dict(BillDateType='all', BillDateType_text='所有日期', noshoukuan='on',
              noshoukuantz='on', DetailField='PartNo', DetailField_text='型号',
              RuKu_PENO='出货单', RuKu_PEDate='出货单', PayMoneyDate_text='应收',
              MainField='Tax', MainField_text='发票类型', no0ysk='on', noquankuan='on',
              CompanyType_text='按公司', OwnerType='OwnerID', OwnerType_text='拥有人',
              MainField2='CurrencyID', MainField2_text='币种')
TOP_FIELDS = ('XiaoShou ChuHuoDan BillID VendorID Types PENO PEDate OwnerID OwnerID_text '
              'PingTaiID PingTaiID_text CompanyName CurrencyID ExchangeRate UserId PayMethod '
              'DiscountAmt DeliveryCharge_YF Descr TaiTouID TaiTouID_text Tax Tax_text Files').split()


class ApiError(RuntimeError):
    pass


class Unmatched(ValueError):
    pass


def now():
    return datetime.now(ZONE)


def folder_receipt_date(relative_path):
    if len(relative_path.parts) == 1:
        return None
    folder = relative_path.parts[0]
    if len(relative_path.parts) != 2 or not re.fullmatch(r'[0-9]{8}', folder):
        raise ValueError('收款日期文件夹应使用 YYYYMMDD 格式')
    try:
        return date.fromisoformat(folder)
    except ValueError:
        raise ValueError('收款日期文件夹包含无效日期') from None


def norm(value):
    return unicodedata.normalize('NFKC', '' if value is None else str(value)).strip()


def money(value):
    value = norm(value)
    if not re.fullmatch(r'-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?', value):
        raise Unmatched('金额无法核对')
    try:
        amount = Decimal(value.replace(',', ''))
        if amount.is_finite() and amount == amount.quantize(Decimal('0.01')):
            return amount
    except (InvalidOperation, ValueError):
        pass
    raise Unmatched('金额无法核对')


def identifier(value):
    return re.fullmatch(r'[1-9][0-9]*', str(value or '')) is not None


def fields(key, values):
    return {f'{key}[{field}]': '' if value is None else str(value) for field, value in values.items()}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class Erp:
    def __init__(self, headers):
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers.update(headers)
        self.http.headers['Accept'] = 'application/json, text/javascript, */*; q=0.01'

    def request(self, method, path, *, raw=False, **kwargs):
        try:
            response = self.http.request(method, ERP + path, timeout=(8, 30),
                                         allow_redirects=False, **kwargs)
        except requests.RequestException as exc:
            raise ApiError(f'ERP 请求中断（{type(exc).__name__}）') from None
        if response.status_code in (301, 302, 303, 307, 308, 401, 403):
            raise ApiError(f'ERP 要求重新认证或拒绝访问（HTTP {response.status_code}）')
        if response.status_code != 200:
            raise ApiError(f'ERP 返回 HTTP {response.status_code}')
        if raw:
            return response.content.decode('utf-8-sig', errors='replace')
        try:
            body = response.json()
        except ValueError:
            raise ApiError('ERP 返回了非 JSON 响应') from None
        if isinstance(body, dict) and (body.get('success') is False or body.get('msg') or
                                       body.get('Msg') or str(body.get('isLogin')).lower() == 'false'):
            raise ApiError('ERP 拒绝了请求或返回了业务提示，需核查原单')
        return body

    def banks(self):
        rows = self.request('GET', '/api/pay/bank/select', params={'BankName': '', 'formData': ''})
        if not isinstance(rows, list):
            raise ApiError('银行列表响应格式变化')
        accounts = {}
        for platform, label in BANKS.items():
            matches = [row for row in rows if norm(row.get('BankName')) == label and row.get('CurrencyID') == 'RMB']
            if len(matches) == 1 and identifier(matches[0].get('BillID')):
                accounts[platform] = matches[0]
        return accounts

    def receivables(self, number, customer):
        search = {**SEARCH, 'PENO': number, 'CompanyName': customer}
        rows = []
        for page in range(1, 101):
            data = self.request('POST', '/api/pay/yingshou/list',
                                params=dict(BillPage='YingShou', pageindex=page, pagesize=100),
                                data={**fields('searchData', search), 'searchData_More': '', 'formData': ''})
            if not isinstance(data, dict) or not isinstance(data.get('rows'), list) or not isinstance(data.get('total'), int):
                raise ApiError('应收列表响应格式变化')
            rows.extend(data['rows'])
            if len(rows) >= data['total']:
                return rows
            if not data['rows']:
                break
        raise ApiError('应收列表分页未取全')

    def draft(self, source_id):
        body = self.request('POST', '/api/sale/chuhuodan/view-build-xsshoukuantz',
                            params={'id': source_id}, data={'BillPage': 'ChuHuoDan', 'id': source_id})
        if not isinstance(body, list) or len(body) != 2 or not all(isinstance(item, dict) for item in body):
            raise ApiError('销售收款通知单取数响应格式变化')
        return body[0], body[1].get('rows')

    def attachments(self, peno, bill_id):
        params = dict(action='init_Bill_Files', BillPage=PAGE, PENO=peno, BillID=bill_id)
        body = self.request('POST', '/api/comm/attachments', params=params, raw=True,
                            data={k: v for k, v in params.items() if k != 'action'} | {'DownloadPENO': peno})
        if 'filesTable' not in body:
            raise ApiError('ERP 附件列表响应格式变化')
        return body

    def upload(self, path, peno):
        content_type = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        with path.open('rb') as source:
            result = self.request('POST', '/api/uploader/attachments', raw=True,
                                  params=dict(BillPage=PAGE, BillID=0, PENO=peno),
                                  data=dict(para='', upload_type='order-pn-pic', id='WU_FILE_0',
                                            name=path.name, type=content_type, size=path.stat().st_size),
                                  files={'file': (path.name, source, content_type)})
        stored = result.strip()
        if not re.fullmatch(r'[a-zA-Z0-9\u4e00-\u9fa5_.-]+', stored) or not stored.lower().endswith(path.suffix.lower()):
            raise ApiError('上传响应未返回 ERP 已接受的附件文件名')
        return stored

    def notice_details(self, bill_id):
        lookup = dict(BillPage=PAGE, id=bill_id)
        detail = self.request('POST', '/api/comm/bill-operations',
                              params=dict(action='View', other_para='', **lookup), data=lookup)
        if not isinstance(detail, list) or len(detail) != 2 or not all(isinstance(part, dict) for part in detail):
            raise ApiError('收款通知详情响应格式变化')
        return detail

    def find_notice(self, state):
        peno = state['notice_no']
        data = self.request(
            'POST', '/api/renshi/xsshoukuantz/list',
            params=dict(BillPage=PAGE, pageindex=1, pagesize=20),
            data={**fields('searchData', {'PENO': peno}), 'searchData_More': '', 'formData': ''},
        )
        if not isinstance(data, dict) or not isinstance(data.get('rows'), list):
            raise ApiError('收款通知列表响应格式变化')
        matching = [row for row in data['rows'] if row.get('PENO') == peno and identifier(row.get('BillID'))]
        if len(matching) != 1:
            return None
        bill_id = str(matching[0]['BillID'])
        header, rows = self.notice_details(bill_id)
        sources = {str(line.get('ChuHuoDanNO') or '') for line in rows.get('rows') or []}
        try:
            valid = (
                str(header.get('BillID')) == bill_id and header.get('PENO') == peno
                and str(header.get('BankID')) == state['bank_id']
                and str(header.get('VendorID')) == state['vendor_id']
                and header.get('CurrencyID') == 'RMB'
                and money(header.get('PayAmount')) == money(state['amount'])
                and sources == {state['shipment']}
            )
        except Unmatched:
            valid = False
        if not valid:
            raise ApiError('ERP 已有同号通知单，但金额、账户、客户或出货单无法核对')
        return {**state, 'stage': 'saved', 'bill_id': bill_id, 'warning': True}

    def save(self, top, lines, stored):
        peno = top['PENO']
        params = dict(action='Save', BillID=0, **SAVE_FLAGS)
        body = self.request('POST', '/api/renshi/xsshoukuantz/operations', params=params, data={
            **fields('TopData', {**top, '_DraftFilePENOs': encoded([peno])}),
            'DetailData': encoded(lines), 'DetailData2': '[]', 'BillData[images]': stored + '$',
            'BillPage': PAGE, 'BillID': 0, **SAVE_FLAGS,
        })
        if not isinstance(body, dict) or not identifier(body.get('BillID')):
            raise ApiError('保存响应未返回有效通知单 ID')
        return str(body['BillID']), str(body.get('PENO') or peno), bool(body.get('PostCommitWarning'))


def match(receivables, number, customer, amount):
    candidates = []
    for row in receivables:
        if row.get('__BillCollaborationPage') != 'ChuHuoDan' or str(row.get('State_ShouKuan')) != '0':
            continue
        if not identifier(row.get('BillID')) or not norm(row.get('PENO')).startswith('CH-'):
            continue
        if number and norm(row['PENO']).upper() != number:
            continue
        if customer and norm(row.get('CompanyName')) != customer:
            continue
        if amount is not None and money(row.get('TotalAmount')) != amount:
            continue
        candidates.append(row)
    if len(candidates) != 1:
        raise Unmatched(f'符合条件的未收款出货单有 {len(candidates)} 条')
    return candidates[0]


def prepare(draft, row, paid, bank, receipt_timestamp):
    data, lines = draft
    if not lines or not isinstance(lines, list):
        raise Unmatched('应收款没有可用于生成通知单的明细')
    peno = re.fullmatch(r'XSTZ-([0-9]{6})-[0-9]+', str(data.get('PENO') or ''))
    valid_draft_dates = {now().strftime('%y%m%d'), receipt_timestamp.strftime('%y%m%d')}
    if not peno or peno[1] not in valid_draft_dates:
        raise ApiError('ERP 未返回有效的通知单号')
    if (data.get('CurrencyID') != 'RMB' or money(data.get('ExchangeRate')) != 1 or
        str(data.get('BillID')) != '0' or str(data.get('Types')) != '1' or
        str(data.get('ChuHuoDan')) != str(row['BillID']) or str(data.get('VendorID')) != str(row['VendorID'])):
        raise Unmatched('通知单来源、客户或币种与应收款不一致')
    for line in lines:
        if (str(line.get('ChuHuoDan')) != str(row['BillID']) or line.get('CurrencyID') != 'RMB' or
            money(line.get('HasPaid')) != money(line.get('Amount'))):
            raise Unmatched('ERP 明细来源、币种或本次收款分配无法核对')
    total = sum(money(line.get('Amount')) for line in lines)
    if total <= 0 or total != money(row['TotalAmount']) or paid is not None and total != paid:
        raise Unmatched('通知单明细金额与应收款或凭证不一致')
    top = {field: data.get(field, '') for field in TOP_FIELDS}
    top.update(KaiDan='', HistoryID='', PayAmount_YuShou='0', isSameCurrencyID='1',
               isFiles='', Types1='1', Balance='', ExchangeRate='1.0000',
               PEDate=receipt_timestamp.strftime('%Y-%m-%d %H:%M:%S'), PayAmount=f'{total:.2f}',
               BankID=bank['BillID'], BankID_text=f"{bank['BankName']}【{bank['AccountName']}】")
    return top, [dict(line, LAY_TABLE_INDEX=i) for i, line in enumerate(lines)]


def fingerprint(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def receipt_images(folder):
    base = folder.resolve()
    entries = list(folder.iterdir())
    directories = [path for path in entries
                   if path.is_dir() and not path.is_symlink() and path.resolve() == base / path.name]
    for directory in directories:
        entries.extend(directory.iterdir())
    return sorted(path for path in entries
                  if not path.is_symlink() and path.is_file() and path.suffix.lower() in EXTENSIONS)


class Inbox:
    def __init__(self, root):
        self.inbox = root / '未收款'
        self.done = root / '已收款'
        self.unknown = root / '未识别'
        self.logs = root / '日志'
        self.pending = root / '.erp-receipts'
        for folder in (self.inbox, self.done, self.unknown, self.logs, self.pending):
            folder.mkdir(parents=True, exist_ok=True)

    def key(self, path):
        return path.relative_to(self.inbox).as_posix()

    def cleanup(self):
        cutoff = (now().date() - timedelta(days=2)).isoformat()
        for path in self.logs.glob('收款通知-*.jsonl'):
            date = path.stem.removeprefix('收款通知-')
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) and date < cutoff:
                path.unlink()

    def log(self, committed, result, path, **details):
        timestamp = now()
        row = dict(time=timestamp.isoformat(timespec='seconds'), file=self.key(path), result=result, **details)
        if committed:
            log_path = self.logs / f'收款通知-{timestamp.date()}.jsonl'
            with log_path.open('a', encoding='utf-8') as out:
                out.write(encoded(row) + '\n')
        print(encoded(row), flush=True)

    def archive(self, path, folder, digest):
        relative = path.relative_to(self.inbox)
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.parent.resolve() != folder.resolve() / relative.parent:
            raise RuntimeError('归档目录被重定向，请检查文件夹位置')
        if target.exists():
            target = target.with_name(f'{path.stem}-{digest[:12]}{path.suffix}')
            if target.exists():
                raise RuntimeError('归档名称冲突，请核对已有文件')
        path.rename(target)

    def checkpoint(self, key, state):
        tmp = self.pending / (key + '.tmp')
        with tmp.open('w', encoding='utf-8') as out:
            out.write(encoded(state))
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(self.pending / (key + '.json'))

    def reserved_shipments(self):
        records = [json.loads(path.read_text(encoding='utf-8')) for path in self.pending.glob('*.json')]
        for path in self.logs.glob('收款通知-*.jsonl'):
            with path.open(encoding='utf-8') as log:
                for line in log:
                    entry = json.loads(line)
                    if entry.get('result') == '已新增':
                        records.append(entry)
        return {item['shipment'] for item in records}


class AttachmentLinks(HTMLParser):
    def __init__(self, filename):
        super().__init__()
        self.filename_literal = filename
        self.filename = re.compile(r'(?<![\w.-])' + re.escape(filename) + r'(?![\w.-])')
        self.in_list = False
        self.depth = 0
        self.in_link = False
        self.found = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'table':
            if self.in_list or 'filesTable' in (attrs.get('class') or '').split():
                self.in_list = True
                self.depth += 1
        if self.in_list and tag in ('a', 'button'):
            self.in_link = any(attrs.get(k) for k in ('href', 'onclick', 'download'))
            values = (attrs.get(k) or '' for k in ('href', 'onclick', 'download', 'title', 'data-filename'))
            if any(self.filename.search(unquote(value)) for value in values):
                self.found = True

    def handle_data(self, data):
        if self.in_list and self.in_link and data.strip() == self.filename_literal:
            self.found = True

    def handle_endtag(self, tag):
        if tag in ('a', 'button'):
            self.in_link = False
        if tag == 'table' and self.in_list:
            self.depth -= 1
            self.in_list = self.depth > 0


def confirm_archive(api, inbox, path, digest, state):
    expected_date = state.get('receipt_date')
    if expected_date:
        header, _ = api.notice_details(state['bill_id'])
        actual_date = re.split(r'[T ]', str(header.get('PEDate') or ''), maxsplit=1)[0]
        if str(header.get('BillID')) != state['bill_id'] or header.get('PENO') != state['notice_no']:
            raise ApiError('已保存通知单的编号无法核对')
        if actual_date != expected_date:
            raise ApiError(f'ERP 收款日期与计划日期 {expected_date} 不一致，原图待核对')
    attachments = api.attachments(state['notice_no'], state['bill_id'])
    links = AttachmentLinks(state['stored'])
    links.feed(attachments)
    if not links.found:
        raise ApiError('通知单已返回 ID，但附件列表尚未核对成功')
    inbox.log(True, '已新增', path, shipment=state['shipment'], notice_no=state['notice_no'],
              bill_id=state['bill_id'], warning=state['warning'], receipt_date=expected_date)
    inbox.archive(path, inbox.done, digest)
    (inbox.pending / (digest + '.json')).unlink()


def process(api, inbox, path, item, banks, committed, archived, reserved, folder_date):
    digest = fingerprint(path)
    pending = inbox.pending / (digest + '.json')
    if pending.exists():
        state = json.loads(pending.read_text(encoding='utf-8'))
        if state.get('source_file', path.name) != inbox.key(path):
            inbox.log(committed, '待核对', path, reason='这张图已有其他目录的提交记录，请核对原处理位置', **state)
            return
        if committed and state.get('stage') == 'save_pending' and {'bank_id', 'vendor_id', 'amount'} <= state.keys():
            recovered = api.find_notice(state)
            if recovered is not None:
                inbox.checkpoint(digest, recovered)
                state = recovered
        if state.get('stage') == 'saved' and committed:
            confirm_archive(api, inbox, path, digest, state)
            archived.add(digest)
        else:
            inbox.log(committed, '待核对', path, reason='已有上传或保存记录，需先核对 ERP', **state)
        return
    if digest in archived:
        inbox.log(committed, '重复图片', path, reason='相同图片已归档')
        if committed:
            inbox.archive(path, inbox.unknown, digest)
        return
    try:
        if not item:
            raise Unmatched('图片识别结果缺失')
        method = item.get('platform')
        if method not in BANKS:
            raise Unmatched('红色印章无法确认微信或支付宝')
        number, customer = norm(item.get('shipment')).upper(), norm(item.get('customer'))
        amount = money(item['amount']) if item.get('amount') is not None else None
        if number and not re.fullmatch(r'CH-[0-9]+-[0-9]+', number):
            raise Unmatched('出货单号格式无法核对')
        if not number and (not customer or amount is None or amount <= 0):
            raise Unmatched('缺少出货单号，客户名称和金额也不齐全')
        if method not in banks:
            raise ApiError('ERP 未返回唯一的目标收款账户')
        row = match(api.receivables(number, customer if not number else ''), number, customer, amount)
        if row['PENO'] in reserved:
            inbox.log(committed, '待核对', path, shipment=row['PENO'], reason='该出货单已有提交记录')
            return
        if money(row.get('YuShouAmount')) != 0:
            raise Unmatched('应收款有预收余额，需人工核对')
        draft = api.draft(row['BillID'])
        receipt_timestamp = now()
        if folder_date is not None:
            receipt_timestamp = datetime.combine(folder_date, receipt_timestamp.timetz())
        top, lines = prepare(draft, row, amount, banks[method], receipt_timestamp)
    except Unmatched as exc:
        inbox.log(committed, '未识别', path, reason=str(exc))
        if committed:
            inbox.archive(path, inbox.unknown, digest)
        return

    shipment = row['PENO']
    receipt_date = receipt_timestamp.date().isoformat()
    if not committed:
        inbox.log(False, '匹配成功', path, shipment=shipment, amount=top['PayAmount'],
                  platform=method, receipt_date=receipt_date)
        return
    peno = top['PENO']
    if '未查询到相关附件' not in api.attachments(peno, 0):
        raise ApiError('ERP 草稿单号已有附件，需先核对避免混入其他凭证')
    state = dict(stage='upload_pending', shipment=shipment, notice_no=peno,
                 source_file=inbox.key(path), receipt_date=receipt_date)
    inbox.checkpoint(digest, state)
    reserved.add(shipment)
    stored = api.upload(path, peno)
    state.update(stage='save_pending', stored=stored, bank_id=str(top['BankID']),
                 vendor_id=str(top['VendorID']), amount=top['PayAmount'])
    inbox.checkpoint(digest, state)
    try:
        bill_id, notice_no, warning = api.save(top, lines, stored)
    except ApiError:
        recovered = api.find_notice(state)
        if recovered is None:
            raise
        state = recovered
    else:
        state.update(stage='saved', bill_id=bill_id, notice_no=notice_no, warning=warning)
    inbox.checkpoint(digest, state)
    confirm_archive(api, inbox, path, digest, state)
    archived.add(digest)


def lock_inbox(lock):
    try:
        if os.name == 'nt':
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise RuntimeError('已有收款批次正在运行') from None


def main():
    parser = argparse.ArgumentParser(description='批量通过 ERP 接口新增销售收款通知单')
    parser.add_argument('mode', choices=['scan', 'preview', 'submit'])
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--clipboard', action='store_true', help='从当前 Chrome 的 ERP 登录校验请求取会话')
    args = parser.parse_args()
    inbox = Inbox(args.root)
    with (inbox.pending / 'run.lock').open('a+b') as lock:
        lock_inbox(lock)
        images = receipt_images(inbox.inbox)
        if args.mode == 'scan' or not images:
            print(encoded([str(path.resolve()) for path in images]))
            return 0
        if not args.manifest:
            parser.error('preview 和 submit 需要 --manifest')
        manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'), parse_float=str)
        if not isinstance(manifest, dict) or any(not isinstance(item, dict) for item in manifest.values()):
            parser.error('识别结果需要以相对未收款目录的路径为键的 JSON 对象')
        committed = args.mode == 'submit'
        candidates = []
        for path in images:
            key = inbox.key(path)
            if key not in manifest:
                continue
            try:
                folder_date = folder_receipt_date(path.relative_to(inbox.inbox))
            except ValueError as exc:
                inbox.log(committed, '待核对', path, reason=str(exc))
                continue
            candidates.append((path, manifest[key], folder_date))
        if not candidates:
            return 0
        if committed:
            inbox.cleanup()
        archived = {fingerprint(path) for path in receipt_images(inbox.done)}
        reserved = inbox.reserved_shipments()
        api = Erp(alpha_headers(clipboard=args.clipboard))
        try:
            banks = api.banks()
            for path, item, folder_date in candidates:
                try:
                    process(api, inbox, path, item, banks, committed, archived, reserved, folder_date)
                except ApiError as exc:
                    inbox.log(committed, '待核对', path, reason=str(exc))
                    return 2
        finally:
            api.http.close()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'执行中止：{exc}', file=sys.stderr)
        sys.exit(2)
