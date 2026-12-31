import type { Metadata } from "next";
import ClinicCampusView from "@/components/ClinicCampusView";
import "./clinic.css";

export const metadata: Metadata = {
  title: "Aarogya Clinic · 3D Campus · Agent OS",
  description: "3D clinic campus for the Clinic pack: clickable zones, live pack activity and honest Backend pending panels.",
};

export default function ClinicCampusPage() {
  return <ClinicCampusView />;
}
