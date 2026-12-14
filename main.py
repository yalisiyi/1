import requests
import json
import time
import pandas as pd
import schedule
import sqlite3
from datetime import date, datetime
from collections import defaultdict
import os
import re
import subprocess
from urllib.parse import urlencode



class ThsWatchlistAPI:
    def __init__(self, cookie_str):
        self.session = requests.Session()
        self.base_url = "https://t.10jqka.com.cn"
        # 设置完整的请求头（模拟真实浏览器）
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/javascript, application/javascript, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Accept-Encoding': 'gzip, deflate, br',
            'Referer': 'https://quote.10jqka.com.cn/',  # 改为行情页来源
            'Origin': 'https://quote.10jqka.com.cn',
            'Sec-Fetch-Dest': 'script',
            'Sec-Fetch-Mode': 'no-cors',
            'Sec-Fetch-Site': 'same-site',
        })
        # 设置 Cookie
        self.session.cookies.update(self._parse_cookie(cookie_str))

    def _parse_cookie(self, cookie_str):
        """解析 Cookie 字符串为字典"""
        cookie_dict = {}
        for item in cookie_str.split(';'):
            item = item.strip()
            if '=' in item:
                key, value = item.split('=', 1)
                cookie_dict[key] = value
        return cookie_dict

    def _parse_jsonp(self, jsonp_str, callback_name):
        pattern = re.compile(fr'{re.escape(callback_name)}\((.*)\);?', re.DOTALL)
        match = pattern.search(jsonp_str)
        if match:
            return json.loads(match.group(1))
        return None

    def add_stock(self, code, marketid):
        """添加股票到「我的自选」。

        旧接口 /newcircle/group/modifySelfStock/ 已失效（恒返回 errorCode -3），
        改用新版自选接口 v1：先查询当前列表，合并后全量写回。
        :param code: 6位股票代码
        :param marketid: '17'（沪市）'33'（深市）'151'（北交所新）'87'（北交所老）
        """
        code = str(code).zfill(6)
        base = 'https://ugc.10jqka.com.cn/optdata/selfstock/open/api/v1'
        ua = ('Hexin_Gphone/11.28.03 (Royal Flush) hxtheme/0 innerversion/G037.09.028.1.32 '
              'followPhoneSystemTheme/0 userid/000000000 getHXAPPAccessibilityMode/0 '
              'hxNewFont/1 isVip/0 getHXAPPFontSetting/normal getHXAPPAdaptOldSetting/0 okhttp/3.14.9')
        headers = {'User-Agent': ua, 'userid': self.session.cookies.get('userid', '')}
        try:
            # 1. 读取当前「我的自选」
            resp = self.session.get(f'{base}/query',
                                    params={'support_all': '0', 'from': 'thspc_hevo'},
                                    headers=headers, timeout=10)
            data = resp.json().get('data', {})
            raw = data.get('selfstock', '')
            version = str(data.get('version', ''))
            codes, types = [], []
            if raw:
                idx = raw.rfind(',')
                codes = [c for c in raw[:idx].split('|') if c]
                types = [t for t in raw[idx + 1:].split('|') if t]

            if code in codes:
                print(f"ℹ️ 股票 {code} 已在自选，跳过")
                return
            codes.append(code)
            types.append(marketid)

            # 2. 全量写回
            value = '|'.join(codes) + ',' + '|'.join(types) + '|'
            form = {'selfstock': value, 'from': 'thspc_hevo',
                    'version': version, 'num': str(len(codes))}
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            resp = self.session.post(f'{base}/modify', data=urlencode(form),
                                     headers=headers, timeout=10)
            result = resp.json()
            if result.get('status_code') == 0:
                print(f"✅ 股票 {code} 添加成功！")
            else:
                print(f"❌ 添加失败: {result}")
        except Exception as e:
            print(f"❌ 请求异常: {e}")

    def get_self_stock(self):
        """测试函数：获取当前自选股列表，验证 Cookie 是否有效"""
        timestamp = int(time.time() * 1000)
        url = f'{self.base_url}/newcircle/group/getSelfStockWithMarket/?callback=selfStock&_={timestamp}'
        response = self.session.get(url, timeout=10)
        if response.status_code == 200:
            result = self._parse_jsonp(response.text, 'selfStock')
            if result and result.get('errorCode') == 0:
                print("✅ 获取自选股成功！")
                return result
            else:
                print(f"❌ 获取失败: {result}")
        return None

def call_add_stock(code):
    ths_api = ThsWatchlistAPI(get_cookie())

    # 根据股票代码自动判断市场：沪市17/深市33/北交所(920新代码151，4xx/8xx老代码87)
    marketid = '33'
    code = str(code).zfill(6)
    if code.startswith('6'):
        marketid = '17'  # 沪市
    elif code.startswith(('0', '3')):
        marketid = '33'  # 深市
    elif code.startswith('920'):
        marketid = '151'  # 北交所（新代码段）
    elif code.startswith(('4', '8')):
        marketid = '87'   # 北交所（老代码段）
    
    ths_api.add_stock(code, marketid)

COOKIE_PATH = '/etc/secrets/wencai_cookie.txt'
if not os.path.exists(COOKIE_PATH):
    COOKIE_PATH = '/etc/secrets/wencai_cookie.txt'

# Cookie 缓存：基于文件修改时间动态加载，无需重启程序
_cookie_cache = {'value': None, 'mtime': 0}

# hexin-v 令牌缓存：避免每次请求都 fork node 子进程
_hexin_v_cache = {'value': None, 'time': 0}
_HEXIN_V_TTL = 300  # 缓存 5 分钟

def get_cookie():
    try:
        mtime = os.path.getmtime(COOKIE_PATH)
        if _cookie_cache['value'] is None or mtime != _cookie_cache['mtime']:
            with open(COOKIE_PATH, 'r') as f:
                _cookie_cache['value'] = f.read().strip()
                _cookie_cache['mtime'] = mtime
                print(f"Cookie已重新加载，长度: {len(_cookie_cache['value'])}")
        return _cookie_cache['value']
    except Exception as e:
        print(f"读取Cookie文件失败: {e}")
        return _cookie_cache['value'] or ''


def get_hexin_v_token():
    """通过 hexin-v.bundle.js 生成 WAF 令牌（带 5 分钟缓存）。

    cookie 中的 v= 令牌会过期导致 401/403，
    而 hexin-v.bundle.js 可程序化生成有效令牌。
    """
    global _hexin_v_cache
    now = time.time()
    if _hexin_v_cache['value'] and (now - _hexin_v_cache['time']) < _HEXIN_V_TTL:
        return _hexin_v_cache['value']
    try:
        # 定位 pywencai 包内的 hexin-v.bundle.js
        import pywencai
        bundle_path = os.path.join(os.path.dirname(pywencai.__file__), 'hexin-v.bundle.js')
        result = subprocess.run(
            ['node', bundle_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10
        )
        token = result.stdout.decode().strip()
        if token:
            _hexin_v_cache['value'] = token
            _hexin_v_cache['time'] = now
            return token
    except Exception as e:
        print(f"生成 hexin-v 令牌失败: {e}")
    return ''


def wencai_get(question, cookie, perpage='100', retry=3, sleep_sec=1):
    """替代 pywencai.get() 的新接口封装。

    问财 API 已迁移至 /unifiedwap/unified-wap/v2/result/get-robot-data，
    请求体需为 application/x-www-form-urlencoded 格式，
    并需携带 hexin-v 请求头（由 hexin-v.bundle.js 生成）。
    数据在 answer[0].txt[0].content.components[0].data 的 columns/datas 中。
    """
    # 使用生成的 hexin-v 令牌（而非 cookie 中易过期的 v= 字段）
    hexin_v = get_hexin_v_token()

    headers_dict = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Cookie': cookie,
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': 'application/json, text/plain, */*',
        'Referer': 'https://www.iwencai.com/unifiedwap/result?querytype=stock',
        'hexin-v': hexin_v,
    }

    # 表单格式的请求体（非 JSON）
    form_data = {
        'question': question,
        'source': 'Ths_iwencai_Xuangu',
        'version': '2.0',
        'secondary_intent': 'stock',
        'rsh': '',
        'page': '1',
        'perpage': perpage,
        'log_info': json.dumps({'input_type': 'click'}),
        'add_info': json.dumps({
            'urp': {'scene': 1, 'company': 1, 'business': 1},
            'contentType': 'json',
            'searchInfo': True
        }),
    }
    body = urlencode(form_data)

    api_url = 'https://www.iwencai.com/unifiedwap/unified-wap/v2/result/get-robot-data'

    count = 0
    last_exc = None
    while count < retry:
        try:
            resp = requests.post(
                api_url,
                data=body,
                headers=headers_dict,
                timeout=(10, 30)
            )

            # 检测 WAF 拦截/验证码 (HTTP 401)
            if resp.status_code == 401:
                try:
                    cap_json = resp.json()
                    cap_url = cap_json.get('data', {}).get('captcha_url', '')
                    print(f"⚠️  问财API返回401，需要验证码 (captcha_url={cap_url})")
                    print("⚠️  Cookie 中的 v= WAF令牌已过期，请刷新Cookie后重试")
                except Exception:
                    print(f"⚠️  问财API返回401，响应内容: {resp.text[:200]}")
                return None

            resp_json = resp.json()

            # 检测响应中是否包含验证码URL
            data_field = resp_json.get('data', {})
            if isinstance(data_field, dict) and 'captcha_url' in data_field:
                print(f"⚠️  问财API返回验证码要求 (captcha_url={data_field.get('captcha_url', '')})")
                print("⚠️  Cookie 中的 v= WAF令牌已过期，请刷新Cookie后重试")
                return None

            answer = data_field.get('answer', []) if isinstance(data_field, dict) else []
            if not answer:
                count += 1
                print(f"  重试{count}: answer为空, status_code={resp_json.get('status_code')}, status_msg={resp_json.get('status_msg')}")
                time.sleep(sleep_sec)
                continue

            txts = answer[0].get('txt', [])
            if not txts:
                count += 1
                print(f"  重试{count}: txts为空")
                time.sleep(sleep_sec)
                continue

            components = txts[0].get('content', {}).get('components', [])
            if not components:
                count += 1
                print(f"  重试{count}: components为空")
                time.sleep(sleep_sec)
                continue

            comp = components[0]
            comp_data = comp.get('data', {})
            columns = comp_data.get('columns', [])
            datas = comp_data.get('datas', [])
            if len(datas) == 0 or len(columns) == 0:
                count += 1
                print(f"  重试{count}: datas或columns为空 (datas={len(datas)}, columns={len(columns)})")
                time.sleep(sleep_sec)
                continue

            col_keys = [c.get('key') for c in columns]
            rows = []
            for rec in datas:
                row = [rec.get(k) for k in col_keys]
                rows.append(row)
            df = pd.DataFrame(rows, columns=col_keys)
            return df

        except Exception as e:
            last_exc = e
            count += 1
            time.sleep(sleep_sec)

    if last_exc:
        print(f"wencai_get 重试{retry}次后失败: {type(last_exc).__name__}: {last_exc}")
    return None

# 钉钉机器人URL
DINGTALK_URL = 'https://oapi.dingtalk.com/robot/send?access_token=0e2c47ee27d28ce98224859cfd34f511a5663774a540cbe1585c29444ba6b483'

DINGTALK_URL2 = 'https://oapi.dingtalk.com/robot/send?access_token=6ae07050b0e52684a248e44ba438fced38c4fa18acf8889798191f41ff997abe'

# 飞书机器人URL
FEISHU_URL = 'https://open.feishu.cn/open-apis/bot/v2/hook/66df619b-4ca0-405c-94d1-9c3751de8f2e'
# 数据库路径  判断路径文件是否存在，如果不存在用另一个
import os
db_path = '/data/sqlite/stock.db'
if not os.path.exists(db_path):
    db_path = '/Users/mazhenzhong/sqlite/stock.db'

# 存储股票价格变化历史的字典，格式: {stock_code: [(timestamp, price_change), ...]}
stock_price_history = defaultdict(list)

# 存储股票最后发送消息时间的字典，格式: {stock_code: timestamp}
last_message_time = {}

# 存储股票最后发送消息时的涨幅，格式：{stock_code: increase_percentage}
last_sent_increase = {}

def query_last_10_day_is_zhangting(zhangting_code, the_day):
    """写入股票价格变化到数据库，并检查前 30 名是否有涨停"""
    try:
        import libsql
        import os

        LOCAL_DB_PATH = "stock.db"  # 例如 "app.db"

        # connection = sqlite3.connect(db_path)
        connection = libsql.connect(LOCAL_DB_PATH, sync_url=os.environ["TURSO_DATABASE_URL"],auth_token=os.environ["TURSO_AUTH_TOKEN"],)
        connection.sync()
        cursor = connection.cursor()
        
        # 2. 获取今天的日期
        today = date.today().strftime('%Y-%m-%d')
    
        # 检查记录是否已存在
        sql_check_exists = "SELECT COUNT(*) FROM zhangting WHERE code = ? AND the_day >= ?"
        cursor.execute(sql_check_exists, (zhangting_code, the_day))
        count = cursor.fetchone()[0]
        
        # 如果记录已存在，不进行更新
        if count > 0:
            print(f"股票 {zhangting_code} 过去10天存在涨停")
            return True 
            
        # the_day 是2026-06-18这种写法  转换为20260618这种写法
        trade_date = the_day.replace('-', '')
        sql_check_exists2 = "SELECT COUNT(*) FROM tushare_a_data WHERE substr(ts_code,1,6) = ? AND trade_date >= ? and pct_chg >= 19.9"
        cursor.execute(sql_check_exists2, (zhangting_code, trade_date)) 
        count = cursor.fetchone()[0]
        if count > 0:
            print(f"股票 {zhangting_code} 过去10天存在涨幅超过19.9%")
            return True 



        return False
        # # 写入一个本地文件中，用于测试
        # with open('zhangting_top30.txt', 'w') as f:
        #     f.write(f"{zhangting_code},{today},{zhangting_time}\n")
        connection.commit()
    except Exception as e:
        print(f"写入数据库时出错：{e}")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

def get_date_info():
    """从SQLite数据库获取日期信息"""
    cursor = None
    connection = None
    try:
        import libsql
        import os
        print("当前连接的 Turso URL:", os.environ.get("TURSO_DATABASE_URL", "未设置")[:30] + "...")
# 尝试列出所有表（不同驱动写法略有差异，可尝试）

        

        LOCAL_DB_PATH = "stock.db"  # 例如 "app.db"

        # connection = sqlite3.connect(db_path)
        connection = libsql.connect(LOCAL_DB_PATH, sync_url=os.environ["TURSO_DATABASE_URL"],auth_token=os.environ["TURSO_AUTH_TOKEN"],)
        connection.sync()
        
        cursor = connection.cursor()
        tables = cursor.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        print("程序看到的表:", tables)
        
        # 获取今天的日期
        today = date.today().strftime('%Y-%m-%d')
        # today='2026-07-31'
        
        # 查询今天的num值
        sql = "SELECT the_day, num FROM date_real WHERE the_day = ?"
        cursor.execute(sql, (today,))
        today_result = cursor.fetchone()
        
        if today_result:
            the_day, num = today_result
            
            # 查询num-9的日期作为begin_date
            sql = "SELECT the_day FROM date_real WHERE num = ?"
            cursor.execute(sql, (num - 9,))
            begin_result = cursor.fetchone()
            
            if begin_result:
                begin_date = begin_result[0]
                # 返回 begin_date, search_date(今天), next_date(今天)
                return begin_date, the_day, the_day
        
        return None, None, None
    except Exception as e:
        print(f"查询数据库时出错: {e}")
        return None, None, None
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

def is_trading_time():
    """Check if current time is within trading hours on a trading day"""
    now = datetime.now()
    weekday = now.weekday()  # Monday is 0, Sunday is 6
    
    # Check if it's a weekend (Saturday or Sunday)
    if weekday >= 5:
        return False
    print(weekday)
    
    # Get current time
    current_time = now.time()
    
    # Define trading hours
    morning_start = datetime.strptime("09:26", "%H:%M").time()
    morning_end = datetime.strptime("11:31", "%H:%M").time()
    afternoon_start = datetime.strptime("13:00", "%H:%M").time()
    afternoon_end = datetime.strptime("15:01", "%H:%M").time()
    
    # Check if current time is within trading hours
    if (morning_start <= current_time <= morning_end) or (afternoon_start <= current_time <= afternoon_end):
        return True
    
    return False

def monitor_stocks():
    """监控股票涨幅，如果超过13%则发送钉钉消息"""
    # Check if it's trading time before proceeding
    
    if not is_trading_time():
        print(f"{datetime.now()} - Not trading time, skipping monitoring...")
        return
        
    try:
        # 从数据库获取日期信息
        begin_date, search_date, next_date = get_date_info()
        
        if not begin_date or not search_date or not next_date:
            print("无法从数据库获取有效的日期信息")
            return
            
        next_date_new = next_date.replace('-', '')
        begin_date_new = begin_date.replace('-', '')
        
        print('日期范围：' + begin_date + ',' + search_date)
        print("当前时间：" + str(datetime.now()))
        #query = "{begin_date}至{search_date}区间涨幅排名前45名 {next_date_new}涨幅".format(
        query = "非主板 20个交易日有过涨停个股 最高涨幅大于6个点 {next_date_new}涨幅".format(
            search_date=search_date, 
            begin_date=begin_date, 
            next_date_new=next_date_new
        )
        print(query)
        
        # 获取问财数据
        # print(get_cookie())
        ck = get_cookie()
        print(f"Cookie长度: {len(ck)}, 包含u_ukey: {'u_ukey' in ck}, 包含userid: {'userid' in ck}")
        print(ck)
        res = wencai_get(question=query, cookie=ck)
        print(res)
        # 检查res是否为None或无效类型
        if res is None:
            print("pywencai返回结果为空")
            return
        
        alert_stocks = []
        drop_stocks = []  # 新增用于存储跌幅超过8%的股票
        
        # print(res.text)
        if res is not None and len(res) > 0:
            # 查找涨幅列索引
            increase_index = -1
            # 查找区间涨跌幅排名列索引
            range_rank_index = -1
            j = 0
            for temp in res:
                if temp == '涨跌幅:前复权[{next_date_new}]'.format(next_date_new=next_date_new):
                    increase_index = j
                elif temp == '区间涨跌幅:前复权排名[{begin_date_new}-{next_date_new}]'.format(begin_date_new=begin_date_new, next_date_new=next_date_new):
                    range_rank_index = j
                j += 1
            
            if increase_index != -1:
                # 转换为列表进行处理
                res_list = res.values.tolist()
                
                # 检查每只股票的涨幅
                for i, record in enumerate(res_list):
                    try:
                        # 确保涨幅数据存在且可转换为浮点数
                        if len(record) > increase_index and record[increase_index] is not None:
                            increase_value = float(record[increase_index])
                            
                            # 获取区间涨跌幅排名
                            range_rank = "未知"
                            if range_rank_index != -1 and len(record) > range_rank_index and record[range_rank_index] is not None:
                                range_rank = record[range_rank_index]
                            
                            # 获取股票代码
                            stock_code = record[0] if len(record) > 0 else 'Unknown'
                            
                            # 记录当前时间的股票价格变化
                            current_time = time.time()
                            stock_price_history[stock_code].append((current_time, increase_value))
                            
                            # 清理超过10分钟的历史记录
                            ten_minutes_ago = current_time - 600  # 10分钟 = 600秒
                            stock_price_history[stock_code] = [
                                (timestamp, price) for timestamp, price in stock_price_history[stock_code] 
                                if timestamp > ten_minutes_ago
                            ]
                            
                            # 准备股票信息
                            # Calculate amplitude (difference between current and minimum value in 10-minute window)
                            amplitude = 0.0
                            min_price_in_window = increase_value  # Default to current value if no history
                            if len(stock_price_history[stock_code]) > 1:
                                prices_in_window = [price for timestamp, price in stock_price_history[stock_code]]
                                min_price_in_window = min(prices_in_window)
                                max_price_in_window = max(prices_in_window)
                                amplitude = max_price_in_window - min_price_in_window
                            
                            # Calculate difference between current gain and minimum gain in 10-minute window
                            gain_diff = increase_value - min_price_in_window
                            
                            # 检查是否是当天首次出现
                            today = datetime.fromtimestamp(current_time).date()
                            is_first_time = stock_code not in last_sent_increase or (isinstance(last_sent_increase[stock_code], dict) and last_sent_increase[stock_code]['date'] != today) or isinstance(last_sent_increase[stock_code], float)
                            stock_info = {
                                'code': stock_code,
                                'name': record[1] if len(record) > 1 else 'Unknown',
                                'increase': increase_value,
                                'range_rank': range_rank,
                                'amplitude': amplitude,
                                'gain_diff': gain_diff,
                                'min_price_in_window': min_price_in_window,
                                'is_first_time': is_first_time
                            }
                            
                            # Always allow alerts for stocks exceeding thresholds
                            should_alert = True
                            
                            # Check if we've already sent a message for this stock with similar increase
                            if stock_code in last_sent_increase:
                                last_increase = last_sent_increase[stock_code]['increase'] if isinstance(last_sent_increase[stock_code], dict) else last_sent_increase[stock_code]
                                increase_diff = abs(increase_value - last_increase)
                                check_time = datetime.fromtimestamp(current_time).time()
                                threshold = 1 if (datetime.strptime("09:30", "%H:%M").time() <= check_time <= datetime.strptime("10:30", "%H:%M").time()) else 2
                                if increase_diff < threshold:
                                    should_alert = False
                                    print(f"{stock_code} 涨幅变化 {increase_diff:.1f}% 小于 {threshold}%，跳过")

                            # 如果涨幅超过4%，记录该股票
                            if increase_value >= 4 and should_alert:
                                if stock_code[0:2] != '60' and stock_code[0:2] != '00':
                                    # 如果涨幅超过17%，不考虑过去是否有涨停
                                    if increase_value >= 17:
                                        alert_stocks.append(stock_info)
                                        last_message_time[stock_code] = current_time
                                        last_sent_increase[stock_code] = {'date': today, 'increase': increase_value}
                                    else:
                                        last_10_day_have_zhangting = query_last_10_day_is_zhangting(stock_code[0:6], begin_date)
                                        if last_10_day_have_zhangting:
                                            alert_stocks.append(stock_info)
                                            # 更新最后消息时间和日期
                                            last_message_time[stock_code] = current_time
                                            last_sent_increase[stock_code] = {'date': today, 'increase': increase_value}
                                #print(f"发现涨幅超过13%的股票: {stock_info}")
                            # 如果跌幅超过8%，也记录该股票
                            elif increase_value < -8.0 and should_alert:
                                drop_stocks.append(stock_info)
                                # 更新最后消息时间和日期
                                last_message_time[stock_code] = current_time
                                last_sent_increase[stock_code] = {'date': today, 'increase': increase_value}
                                print(f"发现跌幅超过8%的股票: {stock_info}")
                    except (ValueError, IndexError) as e:
                        print(f"处理股票数据时出错: {e}")
                        continue
        

        if alert_stocks:
            # Sort alert_stocks by amplitude in descending order
            alert_stocks.sort(key=lambda x: x['gain_diff'], reverse=True)
            
            message = ""
            new_stocks_message = ""
            feishu_message = ''
            for i, stock in enumerate(alert_stocks):
                new_mark = "-新" if stock['is_first_time'] else ""
                message += f"{stock['increase']:.1f}  {stock['name']}排{stock['range_rank'].split('/')[0]}  {stock['gain_diff']:.1f}{new_mark} "
                # 收集新股票信息用于飞书发送
                if stock['is_first_time']:
                    new_stocks_message += f"{stock['increase']:.1f}  {stock['name']}排{stock['range_rank'].split('/')[0]}  {stock['gain_diff']:.1f} "
                    feishu_message += f"{stock['increase']:.1f}  {stock['name']}排"
                    # 调用add_stock把code加上自选
                    print(f"添加股票{stock['code']}到自选")
                    call_add_stock(stock['code'][0:6])
                # 每两条记录后添加一个额外的换行符
                if (i + 1) % 1 == 0 and i < len(alert_stocks) - 1:
                    message += "\n"
                    if stock['is_first_time'] and i < len(alert_stocks) - 1:
                        new_stocks_message += "\n"
                        feishu_message += "\n"
            
            # 发送钉钉消息
            send_dingding(DINGTALK_URL, new_stocks_message)
            # print(f"已发送钉钉通知，共{len(alert_stocks)}只股票涨幅超过13%")
            
            # 如果有新股票，单独发送到飞书群
            if feishu_message:
                send_feishu(FEISHU_URL, feishu_message)
                #print(f"已发送飞书通知，共{len([s for s in alert_stocks if s['is_first_time']])}只新股票")
        
        # 如果有股票跌幅超过8%，也发送钉钉通知
        if drop_stocks:
            # Sort drop_stocks by amplitude in descending order
            drop_stocks.sort(key=lambda x: x['gain_diff'], reverse=True)
            
            message = ""
            for i, stock in enumerate(drop_stocks):
                message += f"{stock['increase']:.1f}  {stock['name']}排{stock['range_rank'].split('/')[0]} {stock['gain_diff']:.1f} "
                # 每两条记录后添加一个额外的换行符
                if (i + 1) % 1 == 0 and i < len(drop_stocks) - 1:
                    message += "\n"
            
            # 发送钉钉消息
            #time.sleep(15)
            #send_dingding(DINGTALK_URL2, message)
            #print(f"已发送钉钉通知，共{len(drop_stocks)}只股票跌幅超过8%")
            
        # 如果没有股票超过阈值，打印提示信息
        if not alert_stocks and not drop_stocks:
            # 发送钉钉消息
            # send_dingding(DINGTALK_URL, "排名前30没有符合条件")
            print("当前没有股票涨幅超过13%或跌幅超过8%")

    except Exception as e:
        import traceback
        print(f"监控过程中出现错误: {e}")
        print("===== 完整堆栈跟踪 =====")
        traceback.print_exc()
        print("===== 调试信息 =====")
        try:
            print(f"Cookie路径: {COOKIE_PATH}")
            print(f"Cookie文件存在: {os.path.exists(COOKIE_PATH)}")
            ck = get_cookie()
            print(f"Cookie长度: {len(ck)}")
            print(f"Cookie前80字符: {ck[:80]}")
            print(f"查询语句: {query if 'query' in dir() else 'query未定义'}")
            print(f"res类型: {type(res) if 'res' in dir() else 'res未定义'}")
            print(f"res值: {res if 'res' in dir() else 'res未定义'}")
        except Exception as e2:
            print(f"收集调试信息时出错: {e2}")
        print("===== 调试信息结束 =====")
        # 发送错误通知
        error_message = f"❌ 日期股票监控程序出现错误: {str(e)}"
        send_dingding(DINGTALK_URL, error_message)



import csv

CSV_PATH = os.getenv("CSV_PATH", "./zhangting.csv")
def import_zhangting_csv():
    """每日导入 zhangting.csv 到 Turso 的 zhangting 表（UPSERT）

    CSV 无表头，按列位置映射：
    0: the_day    1: code      2: name       3: price
    4: increase   5: content   6: ban        7: type
    8: summary    9: first_time 10: end_time
    """
    connection = None
    cursor = None
    try:
        if not os.path.exists(CSV_PATH):
            msg = f"❌ 找不到 CSV 文件: {CSV_PATH}"
            print(msg)
            send_dingding(DINGTALK_URL, msg)
            return

        import libsql
        LOCAL_DB_PATH = "stock.db"
        connection = libsql.connect(
            LOCAL_DB_PATH,
            sync_url=os.environ["TURSO_DATABASE_URL"],
            auth_token=os.environ["TURSO_AUTH_TOKEN"],
        )
        connection.sync()
        cursor = connection.cursor()

        # 建表（幂等）。Turso 不支持 MySQL 的 COMMENT 语法
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS zhangting (
                the_day    TEXT NOT NULL,
                code       TEXT NOT NULL,
                name       TEXT,
                price      REAL,
                increase   REAL,
                content    TEXT,
                ban        INTEGER,
                type       TEXT,
                summary    TEXT,
                first_time TEXT,
                end_time   TEXT,
                PRIMARY KEY (the_day, code)
            )
        """)

        # 兼容已存在但没有主键的旧表：补唯一索引，让 ON CONFLICT 可用
        try:
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_zhangting_the_day_code
                ON zhangting(the_day, code)
            """)
        except Exception as e:
            print(f"⚠️ 创建唯一索引失败（表里可能有重复的 the_day+code）: {e}")

        FIELD_ORDER = [
            "the_day", "code", "name", "price", "increase",
            "content", "ban", "type", "summary", "first_time", "end_time",
        ]

        # 读 CSV：无表头，按位置映射
        rows = []
        with open(CSV_PATH, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            for cells in reader:
                if not cells or all(c.strip() == "" for c in cells):
                    continue
                row = {
                    field: (cells[i].strip() if i < len(cells) else None)
                    for i, field in enumerate(FIELD_ORDER)
                }
                # code 补前导零（防止 Excel 编辑后变成 34）
                code = row.get("code")
                if code and code.isdigit():
                    row["code"] = code.zfill(6)
                rows.append(row)

        if rows:
            print("第一行样例:", rows[0])
        print(f"📄 读取到 {len(rows)} 行 CSV 数据")

        def pick(row, key):
            v = row.get(key)
            if v is None:
                return None
            s = str(v).strip()
            return s if s else None

        def to_number(v):
            if v is None or v == "":
                return None
            try:
                return float(v)
            except (ValueError, TypeError):
                return None

        upsert_sql = """
            INSERT INTO zhangting (
                the_day, code, name, price, increase,
                content, ban, type, summary, first_time, end_time
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(the_day, code) DO UPDATE SET
                name       = excluded.name,
                price      = excluded.price,
                increase   = excluded.increase,
                content    = excluded.content,
                ban        = excluded.ban,
                type       = excluded.type,
                summary    = excluded.summary,
                first_time = excluded.first_time,
                end_time   = excluded.end_time
        """

        upserted = 0
        skipped = 0
        for row in rows:
            the_day = pick(row, "the_day")
            code = pick(row, "code")
            if not the_day or not code:
                skipped += 1
                continue

            cursor.execute(upsert_sql, (
                the_day,
                code,
                pick(row, "name"),
                to_number(pick(row, "price")),
                to_number(pick(row, "increase")),
                pick(row, "content"),
                to_number(pick(row, "ban")),
                pick(row, "type"),
                pick(row, "summary"),
                pick(row, "first_time"),
                pick(row, "end_time"),
            ))
            upserted += 1

        connection.commit()

        msg = f"✅ zhangting 导入完成: total={len(rows)}, upserted={upserted}, skipped={skipped}"
        print(msg)
        send_dingding(DINGTALK_URL, msg)

    except Exception as e:
        import traceback
        msg = f"❌ zhangting 导入失败: {e}"
        print(msg)
        traceback.print_exc()
        send_dingding(DINGTALK_URL, msg)
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

def main():
    """主函数，设置定时任务"""
    # schedule.every().day.at("23:00").do(import_zhangting_csv)
    import_zhangting_csv()

    # 每45秒执行一次监控
    schedule.every(30).seconds.do(monitor_stocks)
    
    print("股票监控程序已启动，每30秒检查一次...")
    
    # 立即执行一次
    monitor_stocks()
    
    # 持续运行
    while True:
        schedule.run_pending()
        time.sleep(1)

def send_dingding(robot_url = 'https://oapi.dingtalk.com/robot/send?access_token=e8a0cf3892ddede0c7cbcb0d2fd108b4d68fb25c9b6d3e23a60c56b5fa034c09', content = 'stock'):
    robot_headers = {
        'content-type': 'application/json'
    }
    formdata = {
        "msgtype": "text",
        "text": {
            "content": content
        },
        "at": {
            "atMobiles": [
            ],
            "isAtAll": False
        }
    }
    #robot_url = 'https://oapi.dingtalk.com/robot/send?access_token=6ae07050b0e52684a248e44ba438fced38c4fa18acf8889798191f41ff997abe'
    #robot_url = 'https://oapi.dingtalk.com/robot/send?access_token=e8a0cf3892ddede0c7cbcb0d2fd108b4d68fb25c9b6d3e23a60c56b5fa034c09'
    #robot_url = 'https://oapi.dingtalk.com/robot/send?access_token=432a46a911a93b8c6b02b710e8f551d44e03c5c5c3a1776baea540edc650d953'

    res = requests.post(robot_url, data=json.dumps(formdata), headers=robot_headers)  # 发送post请求
    #print(res.text)



def send_feishu(webhook_url, content):
    """
    发送消息到飞书机器人
    
    Args:
        webhook_url: 飞书webhook地址
        content: 要发送的文本内容
    """
    headers = {
        'Content-Type': 'application/json'
    }
    
    # 飞书消息格式
    data = {
        "msg_type": "text",
        "content": {
            "text": content
        }
    }
    
    try:
        response = requests.post(webhook_url, headers=headers, data=json.dumps(data))
        if response.status_code == 200:
            print(f"飞书消息发送成功: {content[:50]}...")
        else:
            print(f"飞书消息发送失败: {response.status_code}, {response.text}")
    except Exception as e:
        print(f"发送飞书消息时出错: {e}")

if __name__ == "__main__":
    main()
