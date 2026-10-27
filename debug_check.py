import re
h = open(r'旧版湖南目录\index.html', encoding='utf-8').read()

# 找 script 标签内容
m = re.search(r'<script>(.*?)</script>', h, re.S)
if m:
    js = m.group(1)
    # 检查有没有未替换的模板变量（应该是 {xxx} 格式但没被 Python 替换的）
    # 正常替换后应该是实际值，比如 "2026-10-26"
    # 如果有未替换的，会是 {today_str} 这种
    bad = re.findall(r'\{[a-z_]+\}', js)
    print("JS 里残留的模板变量:")
    for b in set(bad):
        print(f"  {b}")
    
    # 检查 renderCalendar 函数里有没有问题
    if 'todayStr' in js:
        print("\n还有 todayStr 残留！")
    if '{today_str}' in js:
        print("\n还有 {today_str} 残留！")
