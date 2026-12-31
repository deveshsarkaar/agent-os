import LeadDetailView from "@/components/LeadDetailView";

export const metadata = { title: "Lead detail · Ghar Leads" };

export default function LeadDetailPage({ params }: { params: { id: string } }) {
  return <LeadDetailView leadId={Number(params.id)} />;
}
