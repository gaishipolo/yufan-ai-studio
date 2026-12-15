import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Clapperboard, ListPlus, Plus, Smartphone, BookOpen } from 'lucide-react';
import { Button } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { HelpModal } from './HelpModal';
import { NewBreakdownModal } from './NewBreakdownModal';
import { QrAddressModal } from './QrAddressModal';

export type TeardownTab = 'library' | 'products' | 'competitors' | 'compare' | 'ai-insight';

const TABS: { key: TeardownTab; label: string; path: string }[] = [
  { key: 'library', label: '创意库', path: '/teardown/library' },
  { key: 'products', label: '产品', path: '/teardown/products' },
  { key: 'competitors', label: '竞品', path: '/teardown/competitors' },
  { key: 'compare', label: '拆片对比', path: '/teardown/compare' },
  { key: 'ai-insight', label: 'AI 洞察', path: '/teardown/ai-insight' },
];

export type TeardownShellActive = TeardownTab | 'remake' | 'templates' | 'item';

export function TeardownShell({ active, children }: { active: TeardownShellActive; children: ReactNode }) {
  const navigate = useNavigate();
  const [newOpen, setNewOpen] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  return (
    <div className="flex flex-col gap-4">
      <header className="rounded-card border border-line bg-panel px-4 py-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-white">
              <Clapperboard size={17} />
            </span>
            <span className="font-serif text-title font-medium leading-none text-ink">创意拆解</span>
          </div>

          <nav aria-label="创意拆解导航" className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
            {TABS.map((tab) => {
              const on = tab.key === active;
              return (
                <button
                  key={tab.key}
                  type="button"
                  aria-current={on ? 'page' : undefined}
                  onClick={() => navigate(tab.path)}
                  className={cn(
                    'inline-flex h-8 shrink-0 items-center whitespace-nowrap rounded-pill px-3.5 text-xs transition-colors',
                    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 focus-visible:ring-offset-2 focus-visible:ring-offset-panel',
                    on ? 'bg-primary text-white' : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
                  )}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>

          <div className="flex flex-wrap items-center gap-1.5">
            <Button size="sm" icon={<ListPlus size={13} />} onClick={() => navigate('/teardown/remake')}>
              翻拍片单
            </Button>
            <Button size="sm" icon={<Smartphone size={13} />} onClick={() => setQrOpen(true)}>
              手机地址
            </Button>
            <Button id="teardown-new-trigger" size="sm" variant="primary" icon={<Plus size={13} />} onClick={() => setNewOpen(true)}>
              新建拆解
            </Button>
            <Button size="sm" variant="ghost" icon={<BookOpen size={13} />} onClick={() => setHelpOpen(true)}>
              使用说明
            </Button>
          </div>
        </div>
      </header>

      {children}

      <NewBreakdownModal open={newOpen} onClose={() => setNewOpen(false)} />
      <QrAddressModal open={qrOpen} onClose={() => setQrOpen(false)} title="手机地址" path="/teardown/library" />
      <HelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />
    </div>
  );
}
