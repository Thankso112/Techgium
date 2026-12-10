import { PageHeader } from '../../components/shell/PageHeader';
import { EmptyState } from '../../components/ui/States';

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" />
      <EmptyState icon="alert" title="That page doesn’t exist" description="Use the navigation to pick a section." />
    </>
  );
}
