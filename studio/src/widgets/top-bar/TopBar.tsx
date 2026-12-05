import { Link } from 'react-router-dom';
import { Bell, CircleHelp } from 'lucide-react';
import { toast } from '@/shared/lib/toast';
import { Slot } from '@/shared/registry/Slot';
import { BrandMark, IconButton } from '@/shared/ui';
import { APP_BRAND, APP_BRAND_EN, APP_NAME, APP_VERSION, HOME_PATH } from '@/shared/config/app';
import { UserMenu } from '@/widgets/user-menu/UserMenu';
import { ProductSwitch } from './ProductSwitch';

export function TopBar() {
  return (
    <header className="sticky top-0 z-30">
      <div className="flex h-[54px] items-center justify-between border-b border-line bg-panel/85 px-[22px] backdrop-blur-[10px] 2xl:px-7">
        <Link to={HOME_PATH} className="flex min-w-0 items-center gap-2.5">
          <BrandMark size={26} />
          <div className="flex shrink-0 flex-col leading-none whitespace-nowrap">
            <b className="font-serif text-lead font-bold tracking-[3px] text-ink">{APP_BRAND}</b>
            <span className="mt-[3px] font-mono text-micro tracking-[1.6px] text-ink-mute">{APP_BRAND_EN}</span>
          </div>
          {/* 640 以下只留字标：产品名 + 版本号挤在同一行会把字标压成两行（390px 实测） */}
          <div className="hidden h-4 w-px shrink-0 bg-line-strong sm:block" />
          <span className="hidden whitespace-nowrap text-body font-semibold tracking-[.3px] text-ink sm:inline">
            {APP_NAME}
          </span>
          <span className="hidden shrink-0 whitespace-nowrap rounded-pill border border-line-strong bg-panel px-[7px] py-px font-mono text-micro tabular-nums text-ink-mute sm:inline">
            {APP_VERSION}
          </span>
        </Link>

        <div className="flex shrink-0 items-center gap-2">
          {/* 产品切换：只有两个产品都可见时才出现，避免单产品用户看到无意义的开关 */}
          <ProductSwitch />
          {/* 顶栏动作插槽：搜索、全局新建、通知中心等由模块注入 */}
          <Slot name="topbar.actions" />
          <IconButton icon={<Bell size={16} />} label="消息" onClick={() => toast('暂无新消息')} />
          <IconButton icon={<CircleHelp size={16} />} label="帮助" onClick={() => toast('文档中心建设中')} />
          <UserMenu />
        </div>
      </div>

      {/* 胶片齿孔边 —— 全站只这一处。它不是花纹，是一句「这里是剪片的地方」：
          往下滚动时这条边钉在顶部，像片头那道始终在的片边标记。 */}
      <div className="film-edge backdrop-blur-[10px]" aria-hidden />
    </header>
  );
}
