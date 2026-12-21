import { describe, expect, it } from 'vitest';
import { ApiError } from '@/shared/api/types';
import { describeMixcutError, type MixcutErrorDetails } from './errors';

describe('混剪接口错误的人话', () => {
  it('单段池超限：带上现在的数量、上限和「收窄软边界有没有用」', () => {
    const error = new ApiError(
      '这一段可用的素材太多，请收窄范围（文件夹或标签）后再试',
      41302,
      { segmentKey: 's1', count: 6200, maxPool: 5000, hardCount: 1800 },
    );

    expect(describeMixcutError(error)).toBe(
      '这一段可用的素材太多，请收窄范围（文件夹或标签）后再试（段 s1；候选 6200 条，上限 5000 条；去掉目录/标签后 1800 条）',
    );
  });

  it('补充/取消超限：说清哪一段、哪一侧、多少条、上限', () => {
    const error = new ApiError('手动补充或取消的素材条数超过上限，请减少后再试', 42294, {
      segment: 's1',
      kind: 'include',
      count: 501,
      maxManual: 500,
    });

    expect(describeMixcutError(error)).toBe(
      '手动补充或取消的素材条数超过上限，请减少后再试（段 s1；补充 501 条；上限 500 条）',
    );
  });

  it('越界的补充：点名条数与原因', () => {
    const error = new ApiError('补充的素材必须属于当前产品与类别，并且仍然可用', 40092, {
      segment: 's2',
      productId: 'prod_1',
      assetIds: ['lib_a', 'lib_b'],
      reason: '补充的素材在当前产品与类别下没有可用的素材',
    });

    expect(describeMixcutError(error)).toBe(
      '补充的素材必须属于当前产品与类别，并且仍然可用（段 s2；2 条素材；补充的素材在当前产品与类别下没有可用的素材）',
    );
  });

  it('没有 details 时不编造原因，退回后端消息', () => {
    expect(describeMixcutError(new ApiError('产品已归档', 40093))).toBe('产品已归档');
    expect(describeMixcutError(new Error('网络异常'))).toBe('网络异常');
  });

  it('409 可出条数不足：把「最多可出」与每段缺口翻成人话', () => {
    const error = new ApiError('可用素材不够，请减少条数或补充素材', 40901, {
      maxCuts: 2,
      shortages: [{ segmentKey: 's_2', available: 1, missing: 1 }],
    });

    const text = describeMixcutError(error);
    expect(text).toContain('最多可出 2 条');
    expect(text).toContain('段 s_2 差 1 条');
    expect(text).toContain('候选 1');
  });

  it('409 缺 details 片段时仍保留后端消息与 reason 原样', () => {
    const error = new ApiError('可用素材不够，请减少条数或补充素材', 40901, {
      reason: '这一单要 3 条，可出的只有 2 条',
    });

    expect(describeMixcutError(error)).toBe(
      '可用素材不够，请减少条数或补充素材（这一单要 3 条，可出的只有 2 条）',
    );
  });

  it('shortages 支持 reason 字段（重合率限制的缺口原因）', () => {
    const details: MixcutErrorDetails = {
      shortages: [
        {
          segmentKey: '',
          available: 0,
          missing: 1,
          reason: '被重合率限制，凑不出满足阈值的组合',
        },
      ],
    };

    expect(details.shortages?.[0].reason).toBe(
      '被重合率限制，凑不出满足阈值的组合',
    );
  });
});