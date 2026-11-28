/** 无图/加载失败时的封面兜底渐变（按索引轮换）。
 *
 * 纸感体系下不摆高饱和色块：空封面是「暂时没有图」，不是内容本身。
 * 六套暖灰/土色只做轻微色相差，保证相邻卡片不粘连，又不和朱红抢注意力。
 */
const GRADIENTS = [
  'linear-gradient(150deg,#ece6d9 0%,#ded5c4 55%,#cfc4af 100%)',
  'linear-gradient(150deg,#e9e2d3 0%,#d6cdbb 55%,#c2b6a2 100%)',
  'linear-gradient(150deg,#e6e1d6 0%,#d0c9ba 55%,#b9b09e 100%)',
  'linear-gradient(150deg,#e3e0d6 0%,#cbc6b8 55%,#b3ac9c 100%)',
  'linear-gradient(150deg,#e8e0d6 0%,#d5c7b8 55%,#c3ae99 100%)',
  'linear-gradient(150deg,#e2e2da 0%,#c9cbc0 55%,#b0b3a6 100%)',
];

export function coverGradient(seed: string): string {
  let hash = 0;
  for (let i = 0; i < seed.length; i += 1) {
    hash = (hash * 31 + seed.charCodeAt(i)) % 9973;
  }
  return GRADIENTS[hash % GRADIENTS.length];
}
