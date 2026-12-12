import os
import math
import jpholiday
from datetime import datetime
from zoneinfo import ZoneInfo

from common.errors import ValidationError
from common.handler import api_handler

time_format = "%H:%M"
FREE_NYAN_TIME_START = datetime.strptime(os.environ['FREE_NYAN_TIME_START'], time_format)
FREE_NYAN_TIME_END = datetime.strptime(os.environ['FREE_NYAN_TIME_END'], time_format)
FREE_NYAN_TIME_FEE = int(os.environ['FREE_NYAN_TIME_FEE'])

def get_today():
    """日本時間の今日の日付を返す

    Lambda の時刻は UTC のため、date.today() だと日本時間の 0:00〜8:59 は前日になってしまう。
    """
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()

def is_weekend_or_holiday():
    today = get_today()
    if today.weekday() in (5, 6):
        return True
    if jpholiday.is_holiday(today):
        return True
    if today.month == 1 and 1 <= today.day <= 3:
        return True
    return False

def is_kidsday():
    today = get_today()
    if today.month == 1 and 1 <= today.day <= 6:
        return False
    return today.weekday() == 5

def calc_extra_fee(minutes):
    if minutes <= 0:
        return 0
    if minutes <= 30:
        return 1000
    if minutes <= 60:
        return 1500
    extra_units = math.ceil((minutes - 60) / 30)
    return 1500 + 500 * extra_units

def diff_minutes(start, end, fmt='%H:%M'):
    """start/end が文字列または datetime のどちらでも受け取る。差分を分で返す"""
    if isinstance(start, str):
        start = datetime.strptime(start, fmt)
    if isinstance(end, str):
        end = datetime.strptime(end, fmt)
    return int((end - start).total_seconds() // 60)

def parse_time(data, key):
    """HH:MM 形式の時刻を datetime に変換する。不正な場合は ValidationError（400）"""
    if key not in data:
        raise ValidationError(f"必須項目がありません（{key}）")
    value = data[key]
    try:
        return datetime.strptime(value, time_format)
    except (TypeError, ValueError):
        raise ValidationError(f"時刻の形式が不正です（{value}）") from None

def parse_int(data, key, default=None):
    """整数に変換する。不正な場合は ValidationError（400）

    元のコードと同じく int() で変換する（アプリは割引額・物販額を文字列で送るため、数字の文字列も受け付ける）。
    default を指定した項目は省略できる。
    """
    if key not in data:
        if default is None:
            raise ValidationError(f"必須項目がありません（{key}）")
        return default
    value = data[key]
    # true/false や小数・null は受け付けない
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValidationError(f"数値の形式が不正です（{key}）")
    try:
        return int(value)
    except ValueError:
        raise ValidationError(f"数値の形式が不正です（{key}）") from None

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    enterTime = parse_time(data, "enterTime")
    leftTime = parse_time(data, "leftTime")
    adultCount = parse_int(data, "adultCount")
    childCount = parse_int(data, "childCount")
    discountAmount = parse_int(data, "discountAmount", default=0)
    salesAmount = parse_int(data, "salesAmount", default=0)
    freeNyanTimeFlg = data.get("freeNyanTime", False)
    # 元のコードは bool() で変換していたため "false" という文字列でも True になっていた。真偽値以外は受け付けない
    if not isinstance(freeNyanTimeFlg, bool):
        raise ValidationError("フラグの形式が不正です（freeNyanTime）")

    adultUnitPrice = 0
    childUnitPrice = 0

    duration = int((leftTime - enterTime).total_seconds() / 60)

    total_amount = 0
    if freeNyanTimeFlg:
        if enterTime < FREE_NYAN_TIME_START:
            if leftTime <= FREE_NYAN_TIME_END:
                pre_fee = calc_extra_fee(diff_minutes(enterTime, FREE_NYAN_TIME_START))
                # 現状では事前に入られた方からは料金徴収していない
                # adultUnitPrice = FREE_NYAN_TIME_FEE + pre_fee
                # childUnitPrice = FREE_NYAN_TIME_FEE + pre_fee
                adultUnitPrice = FREE_NYAN_TIME_FEE
                childUnitPrice = FREE_NYAN_TIME_FEE
            else:
                pre_fee = calc_extra_fee(diff_minutes(enterTime, FREE_NYAN_TIME_START))
                post_fee = calc_extra_fee(diff_minutes(FREE_NYAN_TIME_END, leftTime))
                # 現状では事前に入られた方からは料金徴収していない
                # adultUnitPrice = FREE_NYAN_TIME_FEE + pre_fee + post_fee
                # childUnitPrice = FREE_NYAN_TIME_FEE + pre_fee + post_fee
                adultUnitPrice = FREE_NYAN_TIME_FEE + post_fee
                childUnitPrice = FREE_NYAN_TIME_FEE + post_fee
        else:
            if leftTime <= FREE_NYAN_TIME_END:
                adultUnitPrice = FREE_NYAN_TIME_FEE
                childUnitPrice = FREE_NYAN_TIME_FEE
            else:
                post_fee = calc_extra_fee(diff_minutes(FREE_NYAN_TIME_END, leftTime))
                adultUnitPrice = FREE_NYAN_TIME_FEE + post_fee
                childUnitPrice = FREE_NYAN_TIME_FEE + post_fee
        total_amount = adultUnitPrice * adultCount + childUnitPrice * childCount - discountAmount + salesAmount
    else:
        if duration <= 30:
            adultUnitPrice = 1200 if is_weekend_or_holiday() else 1000
        elif duration <= 60:
            adultUnitPrice = 1800 if is_weekend_or_holiday() else 1500
        else:
            base = 1800 if is_weekend_or_holiday() else 1500
            extra = ((duration - 60) + 29) // 30 * 500
            adultUnitPrice = base + extra

        if is_kidsday():
            childUnitPrice = adultUnitPrice / 2 if duration > 30 else adultUnitPrice
        else:
            childUnitPrice = adultUnitPrice

        calcAmount = adultCount * adultUnitPrice + childCount * childUnitPrice
        total_amount = int(calcAmount - discountAmount + salesAmount)

    return {
        "status": 0,
        "stayTime": duration,
        "kidsDayFlg": is_kidsday(),
        "adultUnitPrice": adultUnitPrice,
        "adultCount": adultCount,
        "childUnitPrice": childUnitPrice,
        "childCount": childCount,
        "totalAmount": int(total_amount)
    }
