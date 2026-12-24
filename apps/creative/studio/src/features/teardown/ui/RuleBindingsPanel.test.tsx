import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useToastStore } from '@/shared/lib/toast';
import type { TeardownRuleBindings } from '@app/entities/teardown/model/types';
import { RuleBindingsPanel } from './RuleBindingsPanel';

const spies = vi.hoisted(() => ({
  setBinding: vi.fn(),
  deleteBinding: vi.fn(),
  bindings: {
    value: { company: null, products: [] } as TeardownRuleBindings,
  },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useRuleBindings: () => ({
    data: spies.bindings.value,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useTemplates: () => ({
    data: [
      { id: 'builtin', name: '参考图式创意拆解', builtIn: true, revision: 1 },
      { id: 'tpl-custom', name: '精简口播模板', builtIn: false, revision: 2 },
    ],
  }),
  useProducts: () => ({
    data: [
      { id: 'p-01', name: '天火头灯' },
      { id: 'p-02', name: '萤火氛围灯' },
    ],
  }),
  useSetRuleBinding: () => ({ mutateAsync: spies.setBinding, isPending: false }),
  useDeleteRuleBinding: () => ({ mutateAsync: spies.deleteBinding, isPending: false }),
}));

function renderPanel(permissions: string[] = ['teardown:manage', 'teardown:read']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
      <RuleBindingsPanel />
    </AccessProvider>,
  );
}

const companyBound = (templateId: string) => ({
  productId: '',
  productName: '',
  templateId,
  templateName: templateId === 'tpl-custom' ? '精简口播模板' : '参考图式创意拆解',
  updatedBy: '管理员',
  updatedAt: '2026-12-20T10:00:00',
});

describe('拆解规则绑定面板', () => {
  beforeEach(() => {
    spies.setBinding.mockReset();
    spies.deleteBinding.mockReset();
    spies.bindings.value = { company: null, products: [] };
    useToastStore.setState({ items: [] });
  });

  it('设置公司默认模板并提示已保存', async () => {
    spies.setBinding.mockResolvedValue(spies.bindings.value);
    renderPanel();
    const select = screen.getByLabelText('公司默认模板');
    expect(select).toHaveValue('');
    fireEvent.change(select, { target: { value: 'tpl-custom' } });

    await waitFor(() =>
      expect(spies.setBinding).toHaveBeenCalledWith({ productId: '', templateId: 'tpl-custom' }),
    );
    expect(useToastStore.getState().items.map((i) => i.message)).toContain('规则已保存');
    expect(spies.deleteBinding).not.toHaveBeenCalled();
  });

  it('取消公司默认绑定时调用删除接口', async () => {
    spies.bindings.value = { company: companyBound('tpl-custom'), products: [] };
    spies.deleteBinding.mockResolvedValue({ company: null, products: [] });
    renderPanel();
    const select = screen.getByLabelText('公司默认模板');
    expect(select).toHaveValue('tpl-custom');
    fireEvent.change(select, { target: { value: '' } });

    await waitFor(() => expect(spies.deleteBinding).toHaveBeenCalledWith(''));
    expect(useToastStore.getState().items.map((i) => i.message)).toContain('已取消规则绑定');
    expect(spies.setBinding).not.toHaveBeenCalled();
  });

  it('按商品默认可设置与取消，并显示更新人/时间', async () => {
    spies.bindings.value = {
      company: null,
      products: [
        {
          productId: 'p-01',
          productName: '天火头灯',
          templateId: 'tpl-custom',
          templateName: '精简口播模板',
          updatedBy: '管理员',
          updatedAt: '2026-12-20T10:00:00',
        },
      ],
    };
    spies.setBinding.mockResolvedValue(spies.bindings.value);
    spies.deleteBinding.mockResolvedValue({ company: null, products: [] });
    renderPanel();

    const bound = screen.getByLabelText('按商品默认：天火头灯');
    expect(bound).toHaveValue('tpl-custom');
    expect(screen.getByText(/管理员/).textContent).toContain('2026-12-20');

    fireEvent.change(bound, { target: { value: '' } });
    await waitFor(() => expect(spies.deleteBinding).toHaveBeenCalledWith('p-01'));

    const unbound = screen.getByLabelText('按商品默认：萤火氛围灯');
    expect(unbound).toHaveValue('');
    fireEvent.change(unbound, { target: { value: 'builtin' } });
    await waitFor(() =>
      expect(spies.setBinding).toHaveBeenCalledWith({ productId: 'p-02', templateId: 'builtin' }),
    );
  });

  it('只读用户不能修改任何绑定', () => {
    spies.bindings.value = { company: companyBound('tpl-custom'), products: [] };
    renderPanel(['teardown:read']);
    const selects = screen.getAllByRole('combobox');
    expect(selects.length).toBeGreaterThan(0);
    selects.forEach((s) => expect(s).toBeDisabled());
  });

  it('保存失败时提示错误原因', async () => {
    spies.setBinding.mockRejectedValue(new Error('模板已删除'));
    renderPanel();
    fireEvent.change(screen.getByLabelText('公司默认模板'), { target: { value: 'tpl-custom' } });
    await waitFor(() => expect(useToastStore.getState().items.map((i) => i.message)).toContain('模板已删除'));
  });
});
