import type { Metadata } from "next";
import LeadFinderView from "@/components/LeadFinderView";
import "./lead-finder.css";

export const metadata: Metadata = {
  title: "Lead Finder · Prospecting · Agent OS",
  description: "Lead Finder prospecting screen: business type, area and radius se job chalao, 6 stages ka progress dekho, verified contacts aur AI research ke saath results browse karo.",
};

export default function LeadFinderPage() {
  return <LeadFinderView />;
}
