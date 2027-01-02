/* 创意拆解接口路径集中在非 .api.ts 文件里：
 * Phase A 是纯前端 mock 原型，后端还没有这些端点；endpoints.test.ts 会扫描所有
 * entities 下的 .api.ts 路径字面量并与后端生成物比对。等 Phase B 接后端、
 * 由 export-openapi 导出这些端点后，可把这层去掉/替换为真实路径。
 */
const P = '/teardown';
const enc = encodeURIComponent;

export const teardownPaths = {
  creative: {
    list: P + '/creative/items',
    library: P + '/creative/library',
    item: (id: string) => P + '/creative/items/' + enc(id),
    classify: (id: string) => P + '/creative/items/' + enc(id) + '/classification',
    batchClassify: P + '/creative/items/classification/batch',
    upload: P + '/creative/upload',
    links: P + '/creative/links',
    yytBatch: P + '/creative/yyt-batch',
    itemMetrics: (id: string) => P + '/creative/items/' + enc(id) + '/metrics',
    metricLink: (id: string) => P + '/creative/items/' + enc(id) + '/metric-link',
    source: (id: string) => P + '/creative/items/' + enc(id) + '/source',
    shotClip: (id: string) => P + '/creative/items/' + enc(id) + '/shot-clips',
  },
  capture: {
    requests: P + '/capture/devices/requests',
    request: (id: string) => P + '/capture/devices/requests/' + enc(id),
    approve: (id: string) => P + '/capture/devices/requests/' + enc(id) + '/approve',
    reject: (id: string) => P + '/capture/devices/requests/' + enc(id) + '/reject',
    devices: P + '/capture/devices',
    device: (id: string) => P + '/capture/devices/' + enc(id),
  },
  youmi: {
    status: P + '/creative/youmi/status',
    search: P + '/creative/youmi/search',
    importItems: P + '/creative/youmi/import',
    preview: P + '/creative/youmi/preview',
  },
  products: {
    list: P + '/products',
    item: (id: string) => P + '/products/' + enc(id),
    collect: (id: string) => P + '/products/' + enc(id) + '/collect',
  },
  competitors: {
    list: P + '/competitors',
    item: (id: string) => P + '/competitors/' + enc(id),
    collect: (id: string) => P + '/competitors/' + enc(id) + '/collect',
  },
  tags: {
    groups: P + '/tag-groups',
    add: (groupId: string) => P + '/tag-groups/' + enc(groupId) + '/tags',
    item: (tagId: string) => P + '/tags/' + enc(tagId),
  },
  templates: {
    list: P + '/templates',
    item: (id: string) => P + '/templates/' + enc(id),
    duplicate: (id: string) => P + '/templates/' + enc(id) + '/duplicate',
  },
  rules: {
    bindings: P + '/rule-bindings',
  },
  batches: {
    list: P + '/batches',
    item: (id: string) => P + '/batches/' + enc(id),
  },
  reports: {
    listByItem: (itemId: string) => P + '/items/' + enc(itemId) + '/reports',
    batch: P + '/reports/batch',
    create: (itemId: string) => P + '/items/' + enc(itemId) + '/reports',
    item: (id: string) => P + '/reports/' + enc(id),
    resume: (id: string) => P + '/reports/' + enc(id) + '/resume',
    retryFailedShots: (id: string) => P + '/reports/' + enc(id) + '/retry-failed-shots',
    tags: (id: string) => P + '/reports/' + enc(id) + '/tags',
    revise: (id: string) => P + '/reports/' + enc(id) + '/revision',
    originals: (id: string) => P + '/reports/' + enc(id) + '/originals',
    restore: (id: string) => P + '/reports/' + enc(id) + '/restore',
    resplit: (id: string) => P + '/reports/' + enc(id) + '/resplit',
    raw: (id: string) => P + '/reports/' + enc(id) + '/raw',
    evidence: (id: string) => P + '/reports/' + enc(id) + '/evidence',
    feedback: (id: string) => P + '/reports/' + enc(id) + '/feedback',
    mixcutDraft: (id: string) => P + '/reports/' + enc(id) + '/mixcut-draft',
    scripts: (reportId: string) => P + '/reports/' + enc(reportId) + '/scripts',
  },
  feedback: {
    list: P + '/feedback',
    handle: (id: string) => P + '/feedback/' + enc(id) + '/handle',
  },
  compare: {
    list: P + '/compare',
    create: P + '/compare',
    item: (id: string) => P + '/compare/' + enc(id),
    latest: P + '/compare/latest',
    refresh: (id: string) => P + '/compare/' + enc(id) + '/refresh',
  },
  remake: {
    list: P + '/remake-items',
    item: (creativeItemId: string) => P + '/remake-items/' + enc(creativeItemId),
  },
  scripts: {
    list: P + '/scripts',
    item: (id: string) => P + '/scripts/' + enc(id),
    retry: (id: string) => P + '/scripts/' + enc(id) + '/retry',
    package: (id: string) => P + '/scripts/' + enc(id) + '/package-template',
  },
  mobile: {
    lanAddress: P + '/lan-address',
  },
  insight: {
    overview: P + '/insights',
    summarize: P + '/insights/summary',
  },
  uploads: {
    start: P + '/uploads/multipart/start',
    partUrls: (id: string) => P + '/uploads/multipart/' + enc(id) + '/part-urls',
    relayPart: (id: string, n: number) => P + '/uploads/multipart/' + enc(id) + '/parts/' + n,
    fallback: (id: string) => P + '/uploads/multipart/' + enc(id) + '/fallback',
    complete: (id: string) => P + '/uploads/multipart/' + enc(id) + '/complete',
    abort: (id: string) => P + '/uploads/multipart/' + enc(id) + '/abort',
    session: (id: string) => P + '/uploads/multipart/' + enc(id),
  },
  limits: P + '/limits',
  youyou: {
    links: P + '/youyou/links',
  },
  performance: {
    data: P + '/performance/data',
    item: P + '/performance/item',
    group: P + '/performance/group',
    pivot: P + '/performance/pivot',
    pivotCell: P + '/performance/pivot/cell',
    reuse: P + '/performance/reuse',
    methodology: P + '/performance/methodology',
    vocab: P + '/performance/vocab',
    review: P + '/performance/review',
    reviews: P + '/performance/reviews',
    scan: P + '/performance/similarity/scan',
    metricsTemplate: P + '/performance/metrics/template.xlsx',
    metricsImport: P + '/performance/metrics/import-excel',
    metricsPull: P + '/performance/metrics/pull-yyt',
    metricsMatch: P + '/performance/metrics/match',
    metricsMethodology: P + '/performance/metrics/methodology',
  },
  review: {
    overview: P + '/review/overview',
    dimension: P + '/review/dimension',
    item: (itemId: string) => P + '/review/item/' + enc(itemId),
    experiments: P + '/review/experiments',
    experiment: (experimentId: string) => P + '/review/experiments/' + enc(experimentId),
  },
  /* 创意脚本（V9.2 04）：/teardown/content-scripts —— 与翻拍片单的 /teardown/scripts 不是一回事 */
  contentScripts: {
    list: P + '/content-scripts',
    create: P + '/content-scripts',
    item: (id: string) => P + '/content-scripts/' + enc(id),
    versions: (id: string) => P + '/content-scripts/' + enc(id) + '/versions',
    version: (id: string, versionId: string) =>
      P + '/content-scripts/' + enc(id) + '/versions/' + enc(versionId),
  },

  /* 卡审台（V9.2 10）：规则库 K / 预检 / 送审单 Q */
  compliance: {
    rules: P + '/compliance/rules',
    rule: (id: string) => P + '/compliance/rules/' + enc(id),
    rulesImport: P + '/compliance/rules/import',
    checks: P + '/compliance/checks',
    check: (id: string) => P + '/compliance/checks/' + enc(id),
    submissions: P + '/card-submissions',
    submission: (id: string) => P + '/card-submissions/' + enc(id),
    submissionResult: (id: string) => P + '/card-submissions/' + enc(id) + '/result',
  },

  /* 审稿台（V9.2 11）：审稿单 P / 三关与检查单 / 批注 / 结论 */
  reviewOrders: {
    list: P + '/review-orders',
    item: (id: string) => P + '/review-orders/' + enc(id),
    claim: (id: string) => P + '/review-orders/' + enc(id) + '/claim',
    gates: (id: string) => P + '/review-orders/' + enc(id) + '/gates',
    comments: (id: string) => P + '/review-orders/' + enc(id) + '/comments',
    comment: (id: string, commentId: string) =>
      P + '/review-orders/' + enc(id) + '/comments/' + enc(commentId),
    decision: (id: string) => P + '/review-orders/' + enc(id) + '/decision',
  },

  /* 制作单（V9.2 05）：制作单 W / 段位派发 */
  workOrders: {
    list: P + '/work-orders',
    eligible: P + '/work-orders/eligible-versions',
    create: P + '/work-orders',
    item: (id: string) => P + '/work-orders/' + enc(id),
    segments: (id: string) => P + '/work-orders/' + enc(id) + '/segments',
  },

  /* 成片（V9.2 06）：成片 F / 文件上传 */
  deliverables: {
    list: P + '/deliverables',
    upload: P + '/deliverables/upload',
    create: P + '/deliverables',
    item: (id: string) => P + '/deliverables/' + enc(id),
    file: (id: string) => P + '/deliverables/' + enc(id) + '/file',
  },

  shareLinks: P + '/share-links',
  shareLink: (id: string) => P + '/share-links/' + enc(id),
  shareLinkRevoke: (id: string) => P + '/share-links/' + enc(id) + '/revoke',
  entryTickets: P + '/entry-tickets',
  jobs: {
    list: P + '/jobs',
    item: (id: string) => P + '/jobs/' + enc(id),
  },
  exports: {
    reportXlsx: (reportId: string) => P + '/reports/' + enc(reportId) + '/export.xlsx',
    batchXlsx: (batchId: string) => P + '/batches/' + enc(batchId) + '/report.xlsx',
    batchJsonl: (batchId: string) => P + '/batches/' + enc(batchId) + '/export.jsonl',
  },
  insightAgent: {
    threads: P + '/insights/threads',
    thread: (id: string) => P + '/insights/threads/' + enc(id),
    messages: (id: string) => P + '/insights/threads/' + enc(id) + '/messages',
    saved: P + '/insights/saved',
  },
};
