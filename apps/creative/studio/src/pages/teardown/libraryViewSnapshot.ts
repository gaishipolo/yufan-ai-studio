import type { LibraryFilter, LibrarySort } from '@app/entities/teardown/model/selectors';

/** 创意库列表视图快照：从详情返回时恢复筛选、分页与滚动位置。 */
export interface LibraryViewSnapshot {
  searchInput: string;
  sort: LibrarySort;
  filter: LibraryFilter;
  page: number;
  pageKey: string;
  scrollTop: number;
}

/** 详情页 location.state：从创意库进入时带上的来源快照。 */
export interface DetailLocationState {
  fromLibrary?: LibraryViewSnapshot;
}

/** 创意库 location.state：返回时带回来的恢复快照。 */
export interface LibraryLocationState {
  librarySnapshot?: LibraryViewSnapshot;
}
