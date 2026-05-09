import requests


def main():
    url = "https://www.mexc.com/api/platform/futures/api/v1/contract/ticker"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.mexc.com/",
        "Origin": "https://www.mexc.com",
    }
    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"状态码: {response.status_code}")
        if response.status_code == 200:
            data = response.json()
            for item in data:
                if item.get("symbol") == "XAUT_USDT":
                    print(f"成功: 买一 {item['bid1']}, 卖一 {item['ask1']}")
                    break
    except Exception as e:
        print(f"错误: {e}")


if __name__ == "__main__":
    main()
