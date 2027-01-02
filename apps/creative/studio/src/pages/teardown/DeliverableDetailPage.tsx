import { useParams } from 'react-router-dom';
import DeliverableDetail from '@app/features/teardown/deliverables/DeliverableDetail';

export default function DeliverableDetailRoute() {
  const { deliverableId } = useParams<{ deliverableId: string }>();
  if (!deliverableId) return null;
  return <DeliverableDetail deliverableId={deliverableId} />;
}
