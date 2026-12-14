import assert from "node:assert/strict";
import test from "node:test";
import { officialProfessionLinks, publicPhoneDigits } from "../components/social-links.mjs";

test("Florida profession links are fixed publisher URLs and prefill the Bar directory", () => {
  const links = new Map(officialProfessionLinks("Alex M Diaz", "Miami"));
  const bar = new URL(links.get("Florida Bar Member Lookup"));
  assert.equal(bar.origin, "https://www.floridabar.org");
  assert.equal(bar.searchParams.get("fName"), "Alex");
  assert.equal(bar.searchParams.get("lName"), "Diaz");
  assert.equal(bar.searchParams.get("cName"), "Miami");
  assert.equal(new URL(links.get("Florida DOH Practitioner Lookup")).origin, "https://mqa-internet.doh.state.fl.us");
  assert.equal(new URL(links.get("Florida DFS Licensee Search")).origin, "https://licenseesearch.fldfs.com");
  assert.equal(new URL(links.get("Florida Educator Certification")).origin, "https://flcertify.fldoe.org");
});

test("phone parsing accepts public NANP display variants without treating extension text as a phone", () => {
  for (const query of ["5615550199", "+1 (561) 555-0199", "561.555.0199", "561-555-0199"]) {
    assert.equal(publicPhoneDigits(query), "5615550199");
  }
  for (const query of ["5615550199 ext. 5", "561abc5550199", "1234567890", "2 5615550199"]) {
    assert.equal(publicPhoneDigits(query), "");
  }
});
