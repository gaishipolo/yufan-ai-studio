import type { AspectRatio } from '@/entities/task/model/types';
import { db, MOCK_ME_ID, MOCK_ME_NAME, type MockImageJob } from '../db';
import { HttpError, type MockRoute } from '../kernel';

/* ---------------- 生成（同步返回任务 / 生图记录） ---------------- */

export const routes: MockRoute[] = [
  {
    method: 'POST',
    pattern: /^\/generations\/video$/,
    handler: (ctx) => {
      const prompt = String(ctx.body.prompt ?? '').trim();
      if (!prompt) throw new HttpError(400, '画面描述不能为空');
      return db.addTask({
        title: String(ctx.body.title ?? prompt.slice(0, 24)),
        prompt,
        model: String(ctx.body.model ?? 'Seedance 2.5'),
        durationSec: Number(ctx.body.durationSec ?? 15),
        aspectRatio: (ctx.body.aspectRatio as AspectRatio) ?? '9:16',
      });
    },
    status: 201,
  },
  {
    method: 'POST',
    pattern: /^\/generations\/image$/,
    handler: (ctx) => {
      const prompt = String(ctx.body.prompt ?? '').trim();
      if (!prompt) throw new HttpError(400, '提示词不能为空');
      const modelId = ctx.body.model ? String(ctx.body.model) : 'agnes-image-2.5-flash';
      const job: MockImageJob = {
        id: `IMG${Date.now()}`,
        name: prompt.slice(0, 12),
        prompt,
        size: String(ctx.body.size ?? '1024x1024'),
        count: Number(ctx.body.count ?? 1),
        status: 'queued',
        progress: 0,
        model: modelId === 'seedream-3' ? 'Seedream 3' : 'Agnes Image 2.5 Flash',
        modelId,
        // 真实后端成图前 coverUrl 是空串：mock 也留空，占位图与轮询效果才一致
        coverUrl: '',
        outputUrl: null,
        errorMessage: null,
        createdAt: new Date().toISOString(),
        ownerId: MOCK_ME_ID,
        ownerName: MOCK_ME_NAME,
      };
      db.imageJobs.unshift(job);
      return job;
    },
    status: 201,
  },
  {
    // 任务中心里生图详情弹窗的「重新生成」出口，与后端 /images/{id}/retry 同形
    method: 'POST',
    pattern: /^\/images\/([\w-]+)\/retry$/,
    handler: (ctx) => {
      const id = ctx.path.split('/')[2];
      const job = db.imageJobs.find((item) => item.id === id);
      if (!job) throw new HttpError(404, '生图记录不存在');
      if (job.status !== 'failed') throw new HttpError(409, '仅失败的生图任务可以重试');
      job.status = 'queued';
      job.progress = 0;
      job.errorMessage = null;
      job.coverUrl = '';
      job.outputUrl = null;
      // tick() 按 createdAt 推算进度：不重置的话重试刚入队就立刻又完成
      job.createdAt = new Date().toISOString();
      return { id: job.id, status: job.status };
    },
  },
];
