import { redirect } from "next/navigation";

// "Find businesses" lives on /leads; this keeps old links working.
export default function Page() {
  redirect("/leads");
}
