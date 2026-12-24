/** 工作台分块上传模块入口（实现位于 entities 层，供 API 层与页面共用）。 */
export { uploadBlobChunked } from '@app/entities/teardown/api/chunkUpload';
export type { ChunkUploadOptions, UploadClient } from '@app/entities/teardown/api/chunkUpload';
