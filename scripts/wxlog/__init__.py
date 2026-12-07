"""微信 4.x 聊天记录导出与说话方式分析工具链。

模块：
    paths          定位账号目录 / 本人 wxid
    extract_key    提取数据库密钥（4.1+ 走 Config.Cipher，4.0.x 走内存扫描）
    bruteforce_key 暴力定位密钥（兜底手段）
    sqlcipher      SQLCipher 4 页面解密（含自测）
    decrypt        批量解密
    build_db       合成统一分析库
    analyze        说话方式分析报告
    export_chat    导出可读聊天记录
    mdhtml         Markdown -> HTML
"""

__version__ = "1.0.0"