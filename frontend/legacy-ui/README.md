# 旧版界面快照（改版前）

这里是 2026-12-12 界面改版之前的完整前端快照，用来对照和回退。

## 临时对照

新版页脚有「旧版界面」链接，也可以直接在地址后加 `?ui=v1`：

```
http://127.0.0.1:6880/?ui=v1
```

去掉 `?ui=v1` 就回到新版。开发模式（`npm run dev`）同样适用。
两套界面各自加载自己的样式，互不影响。

## 完整回退到旧版

1. 把本目录的 `src/` 整体复制到 `frontend/src/`，覆盖同名文件。
2. 用本目录的 `index.html`、`package.json`、`vite.config.js` 覆盖 `frontend/` 下的同名文件。
3. 删除新版新增、旧版没有的文件（它们不会被旧版引用）：
   - `frontend/src/bootstrap.js`、`load-legacy.js`、`load-modern.js`
   - `frontend/src/components/SlideTransition.vue`
   - `frontend/src/constants/nav.js`
   - `frontend/src/composables/useTheme.js`、`useTabSlide.js`
   - `frontend/src/styles/components.css`、`views.css`
4. 重新构建前端（`cd frontend && npm run build`），后端托管的 `dist/` 才会更新。
5. 不再需要对照时，可以删除整个 `frontend/legacy-ui/` 目录。

## 目录内容

- `src/`：旧版全部源码（视图、组件、样式、动效指令、工具函数）
- `index.html`、`package.json`、`vite.config.js`：旧版入口与构建配置
