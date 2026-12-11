# Coda LX 音源检测中心（第一阶段）

本包用于给现有 `Coda-Smart-Source-Hub` 仓库增加一个静态目录网页。

## 目录
- `web/`：私人音源目录网页
- `scripts/build_catalog.py`：从现有 `dist/manifest.json` 和 `Sources/` 生成目录 JSON

## 放入现有仓库
将压缩包内的 `web` 文件夹和 `scripts/build_catalog.py` 放入仓库根目录，合并到已有 `scripts` 文件夹。不要覆盖现有 `scripts/sync_sources.py`。

## 生成目录
在 GitHub Actions 中，现有同步步骤之后增加：
```yaml
      - name: Build source catalog
        run: python scripts/build_catalog.py
```
并将提交步骤的暂存范围从 `git add Sources dist` 改成：
```yaml
          git add Sources dist web/data
```

## 当前版本的边界
- 只静态读取脚本，不执行第三方 JS。
- 读取 `@name`、`@version`、`@author` 等头部信息。
- 识别可见的平台配置；混淆或动态生成的脚本会标记“待人工识别”。
- 官方 LX Music 文档列出的标准源标识为 `kw/kg/tx/wy/mg/local`。其他标识（如 `qs/bili/ytb/xm`）会单独显示为扩展标识，不能据此认定 Coda 0.1 一定支持。
- “平台已识别”不等于接口连通、搜索成功、歌曲解析成功或实际播放成功。
- 当前网页只是目录展示，尚未部署，也没有登录保护。不要把它公开部署；下一阶段再配置私人访问保护。
- 导入链接沿用同步清单里的代理链接。上游文件可能变化或失效，需要后续检测。
- 自动发现其他公开 LX Music 仓库尚未加入本阶段，下一阶段会增加候选仓库扫描，并把新发现的项目先列为待审核，不会自动执行或重新分发第三方代码。
