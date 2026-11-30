# products/

每个商品一个目录：`products/<slug>/`

建议结构：

```
products/demo/
  brief.json          # 商品标题、价格、图片、交付包
  主图.png
  详情长图.png
  交付包/demo.zip
```

这个目录默认被 `.gitignore` 忽略，避免把客户资料、交付包和个人信息推到公开仓库。
