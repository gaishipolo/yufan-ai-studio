import { useParams } from 'react-router-dom';
import WorkOrderDetailPage from '@app/features/teardown/work-orders/WorkOrderDetail';

export default function WorkOrderDetailRoute() {
  const { workOrderId } = useParams<{ workOrderId: string }>();
  if (!workOrderId) return null;
  return <WorkOrderDetailPage workOrderId={workOrderId} />;
}
