# OPlusBox 桌面界面

参考 Apple 的 [侧栏](https://developer.apple.com/design/human-interface-guidelines/sidebars)、[分栏视图](https://developer.apple.com/design/human-interface-guidelines/split-views)和[分段控件](https://developer.apple.com/design/human-interface-guidelines/segmented-controls)规范。Windows、Linux 和 macOS 共用 Qt Widgets，保留各平台窗口控件和系统字体。图标与手机插画均为原创本地矢量图。

浅色使用白色工作区、浅灰色面板（`#f5f5f7`）和近黑正文（`#1d1d1f`）。深色使用炭黑工作区和浅灰正文。主按钮使用 `#0066cc`，深色主题的文字链接使用亮蓝色。成功、警告和错误分别使用绿、橙和红色，并保留日志文字。紫色流光仅表示刷写进度。

未连接时居中显示手机插画、连接说明和刷新按钮。选中设备后，型号和参数优先显示；工作区宽度不足 760 个逻辑像素时隐藏插画。仅已授权的 ADB 设备显示无线调试和按键控制。

侧栏固定十个入口，顶部按序列号切换设备。EDL 单独选择 9008 设备。刷机页通过分段控件切换三种模式，分区列表占用剩余空间。底部日志支持拖动和收起。危险操作保留文字说明和确认流程。
