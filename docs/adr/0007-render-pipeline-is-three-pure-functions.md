# 渲染管线是三段纯函数

渲染链路由三段纯函数串成,每段各自可 golden test:

```
规则参数(surface) → normalize() → 时间线(canonical) → lower() → ffmpeg 计划
```

`normalize()` 是「规则参数」到「时间线」的唯一转换点,不能省。

## 理由

参考 editly / carrot 的教训:表层可以有语法糖,但必须有全域确定性的 `normalize()` 归一到规范核心,
等价性、缓存、渲染都定义在核心上,不在表层上。少了中间那步,规则与时间线就会有两套真相。

## Consequences

三段都不做 IO,都可单测;渲染的 golden test 只需比对最终 ffmpeg 参数文本。