/** 数组查询参数序列化成 `key=a&key=b`；后端 `Query(list[str])` 不认 axios 默认的 `key[]`。 */
export const REPEATED_ARRAY = { indexes: null } as const;