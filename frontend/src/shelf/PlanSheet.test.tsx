import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";
import { ASK_EVERY_MS, PlanSheet, PLAN_LINES } from "./PlanSheet";
import { planOf } from "./plan-fakes";
import { stopWatchingForLatePlan } from "../ui/latePlan";

const mocks = vi.hoisted(() => ({ plan: vi.fn(), startCheckout: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<typeof import("../api")>()), api: mocks }));
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks(); stopWatchingForLatePlan(); });

test("checkout stays closed while web sales are paused", async () => {
  const onClose = vi.fn();
  const { baseElement } = render(<PlanSheet plan={planOf({ checkout: null })} onClose={onClose} />);
  await screen.findByText(PLAN_LINES.notOffered);
  expect((await axeAA(baseElement)).violations).toEqual([]);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(onClose).toHaveBeenCalledOnce();
});

test("a Polar order opens in its own tab and unlocks the reader after server confirmation", async () => {
  const tab = { opener: window, location: { replace: vi.fn() } };
  const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  const site = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({
    plan: { currency: "USD", monthly: "1299", yearly: "7999" },
  })));
  const url = "https://polar.sh/checkout/example";
  const paid = planOf({ state: "paying", subscribed: true, plan: "yearly", paid_by: "polar", sources: [{
    provider: "polar", plan: "yearly", renews: true, next_date: null, retrying: false, manage_at: "web",
  }] });
  const joined = vi.fn();
  try {
    mocks.startCheckout.mockResolvedValueOnce({ url });
    mocks.plan.mockResolvedValue(paid);
    render(<PlanSheet plan={planOf({ checkout: { provider: "polar" } })}
      onClose={() => {}} onJoined={joined} />);
    const yearly = await screen.findByRole("button", { name: "Choose yearly" });
    expect(screen.getByRole("dialog").textContent).toContain("$79.99");
    expect(screen.getByRole("dialog").textContent).toContain("$12.99");
    vi.useFakeTimers();
    await act(async () => { fireEvent.click(yearly); });
    expect(mocks.startCheckout).toHaveBeenCalledWith("yearly");
    expect(tab.opener).toBeNull();
    expect(tab.location.replace).toHaveBeenCalledWith(url);
    expect(joined).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(ASK_EVERY_MS));
    expect(joined).toHaveBeenCalledWith(paid);
  } finally {
    open.mockRestore();
    site.mockRestore();
  }
});

test("Polar shows catalog prices and starts only the selected web checkout", async () => {
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const fetchSite = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({
    plan: { currency: "USD", monthly: "1299", yearly: "7999" },
  })));
  mocks.startCheckout.mockRejectedValue(new Error("service unavailable"));
  try {
    render(<PlanSheet plan={planOf({ checkout: { provider: "polar" } })} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Choose monthly" }));
    await screen.findByRole("alert");
    expect(mocks.startCheckout).toHaveBeenCalledWith("monthly");
    expect(screen.getByRole("dialog").textContent).toContain("Polar sells this plan");
  } finally {
    open.mockRestore();
    fetchSite.mockRestore();
  }
});

test("a checkout URL outside Polar closes the empty tab and lets the reader retry", async () => {
  const tab = { opener: window, location: { replace: vi.fn() }, close: vi.fn() };
  const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  const catalog = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({
    plan: { currency: "USD", monthly: "1299", yearly: "7999" },
  })));
  try {
    mocks.startCheckout.mockResolvedValue({ url: "https://other.example/checkout" });
    render(<PlanSheet plan={planOf({ checkout: { provider: "polar" } })} onClose={() => {}} />);
    const choice = await screen.findByRole("button", { name: "Choose monthly" });
    fireEvent.click(choice);
    await screen.findByRole("alert");
    expect(tab.close).toHaveBeenCalledOnce();
    expect(tab.location.replace).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(choice);
  } finally {
    open.mockRestore();
    catalog.mockRestore();
  }
});
