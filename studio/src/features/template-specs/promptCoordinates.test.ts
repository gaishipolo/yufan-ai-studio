import { beforeEach, describe, expect, it } from 'vitest';
import {
  CARET_BUFFER,
  commonPrefixLength,
  domCaretValueOffset,
  domPointValueOffset,
  domSelectionValueOffsets,
  domValueLength,
  serializePromptDom,
  setDomCaretAtValueOffset,
  stripCaretBuffer,
} from './promptCoordinates';

function host(html: string): HTMLElement {
  const root = document.createElement('div');
  root.innerHTML = html;
  // 选区 API 只对已挂到文档上的节点稳定；detached DOM 在 jsdom 下会丢 range。
  document.body.appendChild(root);
  return root;
}

beforeEach(() => {
  window.getSelection()?.removeAllRanges();
  document.body.innerHTML = '';
});

const TOKEN = '{{Mixed 1}}';

describe('promptCoordinates：序列化', () => {
  it('token、锚点与光标缓冲区各自还原成值坐标', () => {
    const root = host(
      `<span data-token="${TOKEN}">主图</span>文字` +
        `<span data-anchor="image_1"><span data-caret-buffer="">${CARET_BUFFER}</span>雪原</span>`,
    );

    expect(serializePromptDom(root)).toBe(
      `${TOKEN}文字⟦e:image_1⟧雪原⟦/e⟧`,
    );
  });

  it('只剥缓冲区的零宽字符，作者自己输入的字保留', () => {
    expect(stripCaretBuffer(`${CARET_BUFFER}@${CARET_BUFFER}`)).toBe('@');
  });
});

describe('promptCoordinates：长度与偏移', () => {
  it('胶囊按 token 长度算，锚点段额外包含两侧标记', () => {
    expect(domValueLength(document.createTextNode('雪原'))).toBe(2);
    expect(
      domValueLength(host(`<span data-token="${TOKEN}">主图</span>`).firstChild!),
    ).toBe(TOKEN.length);
    expect(
      domValueLength(
        host('<span data-anchor="image_1">雪原</span>').firstChild!,
      ),
    ).toBe('⟦e:image_1⟧'.length + '⟦/e⟧'.length + 2);
  });

  it('文本、胶囊内侧与锚点段内侧报出同一个值坐标系', () => {
    const root = host(
      `AB<span data-token="${TOKEN}">主图</span>` +
        `<span data-anchor="image_1">雪原</span>`,
    );
    const text = root.firstChild as Text;
    const token = root.querySelector('[data-token]') as HTMLElement;
    const anchorText = root.querySelector('[data-anchor]')!.firstChild as Text;

    expect(domPointValueOffset(root, text, 1)).toBe(1);
    expect(domPointValueOffset(root, token, 1)).toBe(2 + TOKEN.length);
    expect(domPointValueOffset(root, anchorText, 2)).toBe(
      2 + TOKEN.length + '⟦e:image_1⟧'.length + 2,
    );
    expect(domPointValueOffset(document.createElement('p'), text, 0)).toBeNull();
  });

  it('选区起止都换算成值坐标', () => {
    const root = host(`AB<span data-token="${TOKEN}">主图</span>尾`);
    const text = root.firstChild as Text;
    const tail = root.lastChild as Text;
    const range = document.createRange();
    range.setStart(text, 1);
    range.setEnd(tail, 1);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);

    expect(domSelectionValueOffsets(root)).toEqual({
      start: 1,
      end: 2 + TOKEN.length + 1,
    });
    expect(domCaretValueOffset(root)).toBe(2 + TOKEN.length + 1);
  });
});

describe('promptCoordinates：光标落点', () => {
  it('落在胶囊内部时放到胶囊之后，不落进只读 chip', () => {
    const root = host(`AB<span data-token="${TOKEN}">主图</span>尾`);
    const token = root.querySelector('[data-token]') as HTMLElement;

    setDomCaretAtValueOffset(root, 2 + TOKEN.length - 1);

    const range = window.getSelection()!.getRangeAt(0);
    expect(range.startContainer).toBe(root);
    expect(range.startOffset).toBe(Array.from(root.childNodes).indexOf(token) + 1);
  });

  it('落在正文里就落回对应文本节点', () => {
    const root = host(`AB<span data-token="${TOKEN}">主图</span>`);

    setDomCaretAtValueOffset(root, 1);

    const range = window.getSelection()!.getRangeAt(0);
    expect(range.startContainer).toBe(root.firstChild);
    expect(range.startOffset).toBe(1);
  });
});

describe('promptCoordinates：公共前缀', () => {
  it('返回两段文字共同的起始长度', () => {
    expect(commonPrefixLength('主体 {{Mixed 1}} 雪原', '主体 {{Mixed 1}} 山脊')).toBe(
      '主体 {{Mixed 1}} '.length,
    );
    expect(commonPrefixLength('', 'abc')).toBe(0);
  });
});