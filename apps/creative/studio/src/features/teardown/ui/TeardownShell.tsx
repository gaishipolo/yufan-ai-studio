import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { BookOpen, ListPlus, Plus, Smartphone } from 'lucide-react';
import { useCan } from '@/shared/access';
import { Button } from '@/shared/ui';
import { HelpModal } from './HelpModal';
import { NewBreakdownModal } from './NewBreakdownModal';
import { QrAddressModal } from './QrAddressModal';

/** 创意拆解工作台的页内操作条（页面切换已交给顶栏产品切换 + 侧栏导航） */
export function TeardownShell({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const [newOpen, setNewOpen] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-end gap-1.5">
        <Button size="sm" icon={<ListPlus size={13} />} onClick={() => navigate('/teardown/remake')}>
          翻拍片单
        </Button>
        <Button size="sm" icon={<Smartphone size={13} />} onClick={() => setQrOpen(true)}>
          手机地址
        </Button>
        {canManage && (
          <Button id="teardown-new-trigger" size="sm" variant="primary" icon={<Plus size={13} />} onClick={() => setNewOpen(true)}>
            新建拆解
          </Button>
        )}
        <Button size="sm" variant="ghost" icon={<BookOpen size={13} />} onClick={() => setHelpOpen(true)}>
          使用说明
        </Button>
      </div>

      {children}

      <NewBreakdownModal open={newOpen} onClose={() => setNewOpen(false)} />
      <QrAddressModal open={qrOpen} onClose={() => setQrOpen(false)} title="手机地址" path="/teardown/library" />
      <HelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />
    </div>
  );
}
