import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutVoiceoverStatusOut } from '@/shared/api/schema';
import { AsrAutoNotice } from './AsrAutoNotice';

const STATUS: MixcutVoiceoverStatusOut = {
  enabled: true,
  model: 'demo-asr',
  modelVersion: 'demo-v1',
  language: 'zh',
  total: 4,
  succeeded: 2,
  pending: 1,
  running: 1,
  failed: 0,
  noAudio: 1,
  ready: false,
  enqueued: 0,
  failedAssetIds: [],
  failedTruncated: false,
};

describe('AsrAutoNotice', () => {
  it('无 status 显示通用进度文案；有 status 显示已转写 X/Y（Y 排除无音轨）', () => {
    const { rerender } = render(
      <AsrAutoNotice status={null} error="" onRetry={vi.fn()} />,
    );
    expect(screen.getByText('正在自动转写语音…')).toBeInTheDocument();

    rerender(<AsrAutoNotice status={STATUS} error="" onRetry={vi.fn()} />);
    expect(screen.getByText('正在自动转写语音（已转写 2/3）…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '重试' })).not.toBeInTheDocument();
  });

  it('请求错误显示失败 Notice 与重试；无 failed 时重试 retryFailed=false', () => {
    const onRetry = vi.fn();
    render(
      <AsrAutoNotice status={STATUS} error="未安装 faster-whisper" onRetry={onRetry} />,
    );

    expect(screen.getByText('语音转写失败')).toBeInTheDocument();
    expect(screen.getByText('未安装 faster-whisper')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledWith(false);
  });

  it('status.failed>0 显示失败条数；重试 retryFailed=true', () => {
    const onRetry = vi.fn();
    render(
      <AsrAutoNotice
        status={{ ...STATUS, succeeded: 0, pending: 0, running: 0, failed: 2 }}
        error=""
        onRetry={onRetry}
      />,
    );

    expect(screen.getByText('有 2 条素材语音转写失败')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledWith(true);
  });
});
