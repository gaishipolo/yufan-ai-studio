/**
 * 提示词 `contenteditable` 的**值坐标系**。
 *
 * 编辑器里有两种坐标：
 * - **DOM 坐标**：浏览器的 selection/range 落点（text node + offset）；
 * - **值坐标**：`value` 字符串里的字符偏移（锚点标记、token 都占字符）。
 *
 * 两者不相同：胶囊在 DOM 里是一个元素、在值里是一串 `{{Mixed 1}}`；锚点段在
 * DOM 里没有标记、在值里前后各有一对 `⟦e:key⟧`。以前这些换算散在组件内部，
 * 每个调用点各拿一次偏移，漏加一次标记长度，光标/框选就整体漂移。
 *
 * 本模块是唯一 owner：序列化、长度、点→偏移、偏移→光标、选区、公共前缀
 * 都只在这里实现。组件只调这些函数，不再自己遍历 DOM。
 */
import { ANCHOR_CLOSE, anchorOpen } from './defaultText';

/**
 * 光标缓冲区：高亮段首尾各放一个只含零宽字符的文本节点。
 *
 * 没有它时，若高亮段是正文第一段/最后一段，浏览器找不到段外的文本节点放光标，
 * 会把光标塞进高亮段里 —— 作者在段首打「前缀」，字却变成了默认描述的一部分
 * （高亮跟着变大），而不是普通正文。零宽节点给光标一个**段外**的落点。
 *
 * 序列化时只剥**独占**的零宽字符，作者真的打进来的字照常保留。
 */
export const CARET_BUFFER = '\u200b';

/** 缓冲区节点：只含零宽字符、带标记。作者真的在里面打字时它仍有内容。 */
export function isCaretBuffer(node: Node): boolean {
  return node instanceof HTMLElement && node.dataset.caretBuffer === '';
}

/** 剥掉缓冲区专用的零宽字符；作者自己输入的字不动。 */
export function stripCaretBuffer(text: string): string {
  return text.replaceAll(CARET_BUFFER, '');
}

/**
 * 序列化：DOM → 带 token 与锚点的纯文本。这是「界面上是什么」的唯一真相来源。
 *
 * **锚点标记在这里被重建**：DOM 里默认描述段显示的是高亮文字（没有标记），
 * 但 `value` 里必须留着 `⟦e:key⟧…⟦/e⟧` —— 它记着「这段归哪个槽位」，
 * 作者改字后靠它把位置找回来。
 */
export function serializePromptDom(root: HTMLElement): string {
  let out = '';
  for (const node of Array.from(root.childNodes)) {
    /* 缓冲区整体跳过它自己的零宽字符；作者打进来的普通字照常收。 */
    if (isCaretBuffer(node)) {
      out += stripCaretBuffer(node.textContent ?? '');
    } else if (node.nodeType === Node.TEXT_NODE) {
      out += stripCaretBuffer(node.textContent ?? '');
    } else if (node instanceof HTMLElement && node.dataset.token) {
      out += node.dataset.token;
    } else if (node instanceof HTMLElement && node.dataset.anchor) {
      // 默认描述段：包回锚点标记，中间是作者写的字。
      out += `${anchorOpen(node.dataset.anchor)}${serializePromptDom(node)}${ANCHOR_CLOSE}`;
    } else if (node instanceof HTMLElement) {
      // 浏览器有时会自己包一层（粘贴、输入法），递归下去
      out += serializePromptDom(node);
    }
  }
  return out;
}

/** 一串内容在「文本偏移」上占多长：chip 按它的 token 长度算，不按显示名。 */
export function domValueLength(node: Node): number {
  /* 缓冲区在文本偏移上占 0：作者的操作坐标里不该有这个内部节点。 */
  if (isCaretBuffer(node)) return 0;
  if (node.nodeType === Node.TEXT_NODE) {
    return stripCaretBuffer(node.textContent ?? '').length;
  }
  if (node instanceof HTMLElement) {
    if (node.dataset.token) return node.dataset.token.length;
    /* 锚点段：文本偏移上占「标记 + 内容 + 标记」——
       `value` 里锚点占着位置，DOM 里没有，偏移换算必须把它算进去，
       否则光标位置会随着锚点数量漂移。 */
    if (node.dataset.anchor) {
      return (
        anchorOpen(node.dataset.anchor).length +
        ANCHOR_CLOSE.length +
        Array.from(node.childNodes).reduce(
          (sum, child) => sum + domValueLength(child),
          0,
        )
      );
    }
    return Array.from(node.childNodes).reduce(
      (sum, child) => sum + domValueLength(child),
      0,
    );
  }
  return 0;
}

/** 某个 DOM 点在**文本偏移**上落在哪；不在 `root` 里返回 `null`。 */
export function domPointValueOffset(
  root: HTMLElement,
  container: Node,
  offset: number,
): number | null {
  if (!root.contains(container)) return null;

  let acc = 0;
  let found = -1;
  const visit = (node: Node): boolean => {
    /* 锚点段：`value` 里标记占着位置，DOM 里没有。
       进去之前加开始标记的长度，出来之后加结束标记的长度 ——
       否则同一段文字在有锚点与无锚点两种正文里偏移不一样。 */
    const anchor = node instanceof HTMLElement ? node.dataset.anchor : undefined;
    if (anchor) acc += anchorOpen(anchor).length;

    if (node === container) {
      if (node.nodeType === Node.TEXT_NODE) {
        /* 缓冲区里的光标折算成 0（它前面的字已在别处计过），
           这样「在段首缓冲区打字」得到的位置正好在锚点之前。 */
        if (node.parentElement && isCaretBuffer(node.parentElement)) {
          /* 缓冲区首字符是零宽（序列化时不算），之后作者打进来的字才算偏移。
             光标在 `@` 后面时必须报出那个 `@` 的位置，否则 @ 候选检测失效。 */
          const visible = Math.max(
            0,
            Math.min(offset, (node.textContent ?? '').length) - 1,
          );
          found = acc + visible;
          return true;
        }
        acc += Math.min(offset, stripCaretBuffer(node.textContent ?? '').length);
      } else if (node instanceof HTMLElement && node.dataset.token) {
        /* 胶囊是**一整枚**：边界落在它上面时，offset 1 = 它的**末尾**。
           这里必须按 token 长度算 —— 按子节点（显示名）长度算会把选区截短，
           「主图 {{Mixed 1}}」被切成「主图 {{M」+「ixed 1}}」。 */
        acc += offset > 0 ? domValueLength(node) : 0;
      } else {
        for (let i = 0; i < offset; i += 1) {
          const child = node.childNodes[i];
          if (child) acc += domValueLength(child);
        }
      }
      found = acc;
      return true;
    }
    if (
      node.nodeType === Node.TEXT_NODE ||
      (node instanceof HTMLElement && node.dataset.token)
    ) {
      acc += domValueLength(node);
      return false;
    }
    let hit = false;
    for (const child of Array.from(node.childNodes)) {
      if (visit(child)) {
        hit = true;
        break;
      }
    }
    // 没在里面找到：这个锚点整段算过去了（标记 + 内容 + 标记）。
    if (anchor && !hit) acc += ANCHOR_CLOSE.length;
    return hit;
  };
  /* 从 root **自己**开始走：选区边界可能就落在 root 上 —— 用户框选到正文
     末尾时，浏览器把终点表示成「root 的第 N 个子节点之后」，容器是 root。 */
  visit(root);
  return found >= 0 ? found : null;
}

/**
 * 整条选区在**文本偏移**上的起止。
 *
 * 粘贴要知道「从哪到哪」：光标处插入是 `start === end`，选中一段再粘是替换。
 */
export function domSelectionValueOffsets(
  root: HTMLElement,
): { start: number; end: number } | null {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return null;
  const range = selection.getRangeAt(0);
  const start = domPointValueOffset(root, range.startContainer, range.startOffset);
  const end = domPointValueOffset(root, range.endContainer, range.endOffset);
  if (start === null || end === null) return null;
  return { start, end };
}

/** 当前光标在**文本偏移**上的位置。 */
export function domCaretValueOffset(root: HTMLElement): number {
  return domSelectionValueOffsets(root)?.end ?? 0;
}

/** 两段文字从头开始有多长是一样的 —— 也就是「这次改动从哪儿起头」。 */
export function commonPrefixLength(a: string, b: string): number {
  let index = 0;
  while (index < a.length && index < b.length && a[index] === b[index]) index += 1;
  return index;
}

/** 把光标放到「文本偏移」处。落在胶囊内部时放到它后面。 */
export function setDomCaretAtValueOffset(root: HTMLElement, offset: number): void {
  const selection = window.getSelection();
  if (!selection) return;

  let acc = 0;
  let point: { node: Node; offset: number } | null = null;

  const visit = (node: Node): boolean => {
    /* 锚点段：`value` 里标记占着位置，DOM 里没有。
       进去之前加开始标记的长度，出来之后加结束标记的长度。 */
    const anchor = node instanceof HTMLElement ? node.dataset.anchor : undefined;
    if (anchor) acc += anchorOpen(anchor).length;

    if (node.nodeType === Node.TEXT_NODE) {
      /* 缓冲区：偏移上占 0，只在 offset 正好落在它这里时作为落点。
         作者打字时光标停在缓冲区里，重绘后要放回同一处。 */
      if (node.parentElement && isCaretBuffer(node.parentElement)) {
        if (acc >= offset) {
          point = {node, offset: 0};
          return true;
        }
        return false;
      }
      const len = stripCaretBuffer(node.textContent ?? '').length;
      if (acc + len >= offset) {
        point = { node, offset: Math.max(0, offset - acc) };
        return true;
      }
      acc += len;
      return false;
    }
    if (node instanceof HTMLElement && node.dataset.token) {
      const len = node.dataset.token.length;
      if (acc + len >= offset) {
        /* 光标不该落进胶囊里（它是 contenteditable=false）：
           放到这枚胶囊**之后**。 */
        const parent = node.parentNode ?? root;
        point = { node: parent, offset: Array.from(parent.childNodes).indexOf(node) + 1 };
        return true;
      }
      acc += len;
      return false;
    }
    let hit = false;
    for (const child of Array.from(node.childNodes)) {
      if (visit(child)) {
        hit = true;
        break;
      }
    }
    if (anchor && !hit) acc += ANCHOR_CLOSE.length;
    return hit;
  };
  for (const child of Array.from(root.childNodes)) {
    if (visit(child)) break;
  }

  const range = document.createRange();
  if (point) {
    const { node, offset: at } = point as { node: Node; offset: number };
    const limit =
      node.nodeType === Node.TEXT_NODE
        ? (node.textContent ?? '').length
        : node.childNodes.length;
    range.setStart(node, Math.min(at, limit));
    range.collapse(true);
  } else {
    range.selectNodeContents(root);
    range.collapse(false);
  }
  selection.removeAllRanges();
  selection.addRange(range);
}