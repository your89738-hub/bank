
// =====================================
// OPENFLOW AI - FRONTEND BACKEND CONNECT
// =====================================

const API_URL = "/api";

// Bootstrap Components
const customerModalElement = document.getElementById("customerModal");
const toastElement = document.getElementById("appToast");

const customerModal = customerModalElement
    ? new bootstrap.Modal(customerModalElement)
    : null;

const toast = toastElement
    ? new bootstrap.Toast(toastElement)
    : null;

const toastMessage = document.getElementById("toastMessage");

// =====================================
// TOAST MESSAGE
// =====================================

function showToast(message) {
    if (toastMessage && toast) {
        toastMessage.textContent = message;
        toast.show();
    } else {
        alert(message);
    }
}

// =====================================
// API REQUEST
// =====================================

async function apiRequest(url, options = {}) {
    const response = await fetch(`${API_URL}${url}`, {
        ...options,
        headers: {
            "Content-Type": "application/json",
            ...options.headers
        }
    });

    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.error || data.message || "API request failed");
    }

    return data;
}

// =====================================
// CUSTOMER MODAL
// =====================================

function openCustomerModal() {

    const form = document.getElementById("customerForm");

    if (form) form.reset();

    document.getElementById("customerModalTitle").textContent =
        "Add New Customer";

    customerModal?.show();
}

[
    "addCustomerCard",
    "addCustomerTop",
    "addCustomerPage"
].forEach(id => {

    const button = document.getElementById(id);

    if (button) {
        button.addEventListener("click", openCustomerModal);
    }

});

// =====================================
// LOAD CUSTOMERS FROM BACKEND
// =====================================

async function loadCustomers() {

    try {

        const data = await apiRequest("/customers");

        const customers = Array.isArray(data)
            ? data
            : data.customers || [];

        renderCustomers(customers);

    } catch (error) {

        console.error("Customer Loading Error:", error);
        showToast("Unable to load customers from server.");

    }

}

// =====================================
// DISPLAY CUSTOMER TABLE
// =====================================

function renderCustomers(customers) {

    const tbody = document.getElementById("customerTableBody");

    if (!tbody) return;

    tbody.innerHTML = "";

    customers.forEach(customer => {

        const row = document.createElement("tr");

        const customerId =
            customer.id ?? customer.customer_id ?? "";

        const name = customer.name ?? "";
        const branch = customer.branch ?? "";
        const type = customer.type ?? "";

        row.dataset.branch = branch;

        [customerId, name, branch, type].forEach(value => {

            const cell = document.createElement("td");

            cell.textContent = value;

            row.appendChild(cell);

        });

        const action = document.createElement("td");

        const view = document.createElement("button");

        view.className = "btn btn-outline-primary btn-sm view-btn";
        view.textContent = "View";

        action.appendChild(view);
        row.appendChild(action);

        tbody.appendChild(row);

    });

    filterCustomers();

}

// =====================================
// ADD CUSTOMER - SAVE TO BACKEND
// =====================================

const customerForm = document.getElementById("customerForm");

if (customerForm) {

    customerForm.addEventListener("submit", async event => {

        event.preventDefault();

        const name = document.getElementById("newName").value.trim();
        const branch = document.getElementById("newBranch").value;
        const type = document.getElementById("newType").value;

        if (!name || !branch || !type) {

            showToast("Please fill in all customer fields.");
            return;

        }

        try {

            await apiRequest("/customers", {

                method: "POST",

                body: JSON.stringify({
                    name: name,
                    branch: branch,
                    type: type
                })

            });

            customerModal?.hide();

            await loadCustomers();

            showToast("Customer added successfully!");

        } catch (error) {

            console.error("Add Customer Error:", error);

            showToast(error.message);

        }

    });

}

// =====================================
// SEARCH AND BRANCH FILTER
// =====================================

function filterCustomers() {

    const searchInput = document.getElementById("customerSearch");
    const branchInput = document.getElementById("branchFilter");

    const tbody = document.getElementById("customerTableBody");

    if (!searchInput || !branchInput || !tbody) return;

    const search = searchInput.value.toLowerCase().trim();

    const branch = branchInput.value;

    const rows = [...tbody.querySelectorAll("tr")];

    let visible = 0;

    rows.forEach(row => {

        const matchesText =
            row.textContent.toLowerCase().includes(search);

        const matchesBranch =
            branch === "all" || row.dataset.branch === branch;

        const show = matchesText && matchesBranch;

        row.classList.toggle("d-none", !show);

        if (show) visible++;

    });

    const emptyState = document.getElementById("emptyState");

    if (emptyState) {
        emptyState.classList.toggle("d-none", visible !== 0);
    }

}

document.getElementById("customerSearch")
    ?.addEventListener("input", filterCustomers);

document.getElementById("branchFilter")
    ?.addEventListener("change", filterCustomers);

// Global Search

document.getElementById("globalSearch")
    ?.addEventListener("input", event => {

        const searchInput = document.getElementById("customerSearch");

        if (searchInput) {
            searchInput.value = event.target.value;
        }

        showPage("customers");

        filterCustomers();

    });

// =====================================
// VIEW CUSTOMER DETAILS
// =====================================

document.getElementById("customerTableBody")
    ?.addEventListener("click", event => {

        if (!event.target.classList.contains("view-btn")) return;

        const row = event.target.closest("tr");

        const cells = row.querySelectorAll("td");

        showToast(
            `${cells[1].textContent} · ${cells[0].textContent} · ${cells[2].textContent} · ${cells[3].textContent}`
        );

    });

// =====================================
// LOAD DASHBOARD DATA
// =====================================

async function loadDashboard() {

    try {

        const data = await apiRequest("/dashboard");

        const dashboardFields = {

            total_customers: "totalCustomers",
            total_applications: "totalApplications",
            pending_applications: "pendingApplications",
            completed_applications: "completedApplications"

        };

        Object.entries(dashboardFields).forEach(([key, id]) => {

            const element = document.getElementById(id);

            if (element) {
                element.textContent = data[key] ?? 0;
            }

        });

    } catch (error) {

        console.error("Dashboard Error:", error);

    }

}

// =====================================
// PAGE NAVIGATION
// =====================================

function showPage(page) {

    const pages = {

        dashboard: "dashboardPage",
        applications: "applicationsPage",
        customers: "customersPage",
        settings: "settingsPage"

    };

    Object.entries(pages).forEach(([key, id]) => {

        const element = document.getElementById(id);

        if (element) {
            element.classList.toggle("d-none", key !== page);
        }

    });

    document.querySelectorAll(
        ".side-nav .nav-link[data-page]"
    ).forEach(link => {

        link.classList.toggle(
            "active",
            link.dataset.page === page
        );

    });

    const breadcrumb = document.getElementById("breadcrumbPage");

    if (breadcrumb) {

        breadcrumb.textContent =
            page.charAt(0).toUpperCase() + page.slice(1);

    }

    document.getElementById("sidebar")
        ?.classList.remove("open");

}

// Navigation Links

document.querySelectorAll(
    ".side-nav .nav-link[data-page]"
).forEach(link => {

    link.addEventListener("click", event => {

        event.preventDefault();

        showPage(link.dataset.page);

    });

});

// View All Customers

document.getElementById("viewAll")
    ?.addEventListener("click", event => {

        event.preventDefault();

        showPage("customers");

        loadCustomers();

    });

// Mobile Sidebar

document.getElementById("menuToggle")
    ?.addEventListener("click", () => {

        document.getElementById("sidebar")
            ?.classList.toggle("open");

    });

// Logout

document.getElementById("logoutBtn")
    ?.addEventListener("click", event => {

        event.preventDefault();

        showToast("Logout authentication is not configured yet.");

    });

// =====================================
// FORM UPLOAD BUTTON
// =====================================

document.getElementById("uploadFormBtn")
    ?.addEventListener("click", () => {

        showToast("Please connect the document upload API to enable OCR.");

    });

// =====================================
// INITIALIZE APPLICATION
// =====================================

document.addEventListener("DOMContentLoaded", () => {

    loadDashboard();

    loadCustomers();

});