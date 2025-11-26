/**
 * Purchase Request & Approval System - Frontend JavaScript
 * Using Fetch API for AJAX calls (no page reload)
 * Following clean code principles
 */

const API_BASE_URL = "http://localhost:5000/api";

// Global state
let availableItems = [];
let currentRequest = null;

// ==================== INITIALIZATION ====================

document.addEventListener("DOMContentLoaded", function () {
  loadItems();

  // Form submission handler
  document
    .getElementById("purchaseRequestForm")
    .addEventListener("submit", handleFormSubmit);
});

// ==================== TAB SWITCHING ====================

function switchTab(tab) {
  // Update tab buttons
  document
    .querySelectorAll(".tab-btn")
    .forEach((btn) => btn.classList.remove("active"));
  event.target.classList.add("active");

  // Update tab content
  document
    .querySelectorAll(".tab-content")
    .forEach((content) => content.classList.remove("active"));

  if (tab === "employee") {
    document.getElementById("employeeTab").classList.add("active");
  } else {
    document.getElementById("managerTab").classList.add("active");
    loadRequests();
  }
}

// ==================== ALERT FUNCTIONS ====================

function showAlert(message, type = "success") {
  const alertContainer = document.getElementById("alertContainer");
  const alert = document.createElement("div");
  alert.className = `alert alert-${type}`;
  alert.textContent = message;

  alertContainer.innerHTML = "";
  alertContainer.appendChild(alert);

  // Auto-hide after 5 seconds
  setTimeout(() => {
    alert.remove();
  }, 5000);
}

// ==================== LOAD ITEMS FROM API ====================

async function loadItems() {
  try {
    const response = await fetch(`${API_BASE_URL}/items`);
    const result = await response.json();

    if (result.success) {
      availableItems = result.data;
      populateItemSelects();
    } else {
      showAlert("Failed to load items", "error");
    }
  } catch (error) {
    console.error("Error loading items:", error);
    showAlert("Error connecting to server", "error");
  }
}

function populateItemSelects() {
  const selects = document.querySelectorAll(".item-select");

  selects.forEach((select) => {
    // Save old selected value (if any)
    const oldValue = select.value;

    // Reset dropdown
    select.innerHTML = '<option value="">Select Item</option>';

    // Add items from master
    availableItems.forEach((item) => {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = `${item.name} - ₹${item.rate.toFixed(2)}`;
      option.dataset.rate = item.rate;
      select.appendChild(option);
    });

    // Restore previously selected value (if valid)
    if (oldValue) {
      select.value = oldValue;
    }
  });
}

// ==================== ITEM ROW MANAGEMENT ====================

function addItemRow() {
  const container = document.getElementById("itemsContainer");
  const newRow = document.createElement("div");
  newRow.className = "item-row";
  newRow.innerHTML = `
        <div class="form-group">
            <select class="item-select" required>
                <option value="">Select Item</option>
            </select>
        </div>
        <div class="form-group">
            <input type="number" class="item-quantity" min="1" value="1" required placeholder="Quantity">
        </div>
        <button type="button" class="btn btn-danger btn-small" onclick="removeItemRow(this)">Remove</button>
    `;

  container.appendChild(newRow);
  populateItemSelects();
}

function removeItemRow(button) {
  const container = document.getElementById("itemsContainer");
  const rows = container.querySelectorAll(".item-row");

  // Keep at least one row
  if (rows.length > 1) {
    button.closest(".item-row").remove();
  } else {
    showAlert("At least one item is required", "error");
  }
}

// ==================== FORM SUBMISSION ====================

async function handleFormSubmit(event) {
  event.preventDefault();

  const employeeName = document.getElementById("employeeName").value.trim();
  const remarks = document.getElementById("remarks").value.trim();

  // Collect items
  const itemRows = document.querySelectorAll(".item-row");
  const items = [];
  let isValid = true;

  itemRows.forEach((row) => {
    const select = row.querySelector(".item-select");
    const quantity = row.querySelector(".item-quantity");

    if (select.value && quantity.value > 0) {
      items.push({
        item_id: parseInt(select.value),
        quantity: parseInt(quantity.value),
      });
    } else {
      isValid = false;
    }
  });

  if (!isValid) {
    showAlert("Please fill all item fields correctly", "error");
    return;
  }

  if (items.length === 0) {
    showAlert("Please add at least one item", "error");
    return;
  }

  // Prepare request body
  const requestBody = {
    employee_name: employeeName,
    remarks: remarks,
    items: items,
  };

  try {
    const response = await fetch(`${API_BASE_URL}/requests`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(requestBody),
    });

    const result = await response.json();

    if (result.success) {
      showAlert("Purchase request created successfully!", "success");

      // Reset form
      document.getElementById("purchaseRequestForm").reset();

      // Reset items to one row
      const container = document.getElementById("itemsContainer");
      container.innerHTML = `
                <div class="item-row">
                    <div class="form-group">
                        <select class="item-select" required>
                            <option value="">Select Item</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <input type="number" class="item-quantity" min="1" value="1" required placeholder="Quantity">
                    </div>
                    <button type="button" class="btn btn-danger btn-small" onclick="removeItemRow(this)">Remove</button>
                </div>
            `;
      populateItemSelects();

      // Show request details
      setTimeout(() => {
        showAlert(
          `Request ID: ${
            result.data.id
          } | Total Amount: ₹${result.data.total_amount.toFixed(2)}`,
          "success"
        );
      }, 100);
    } else {
      showAlert(result.error || "Failed to create request", "error");
    }
  } catch (error) {
    console.error("Error creating request:", error);
    showAlert("Error connecting to server", "error");
  }
}

// ==================== LOAD REQUESTS ====================

async function loadRequests() {
  const loading = document.getElementById("loading");
  const tableContainer = document.getElementById("requestsTable");
  const tableBody = document.getElementById("requestsTableBody");

  loading.style.display = "block";
  tableContainer.style.display = "none";

  try {
    const response = await fetch(`${API_BASE_URL}/requests`);
    const result = await response.json();

    if (result.success) {
      tableBody.innerHTML = "";

      if (result.data.length === 0) {
        tableBody.innerHTML =
          '<tr><td colspan="6" style="text-align: center; color: #666;">No purchase requests found</td></tr>';
      } else {
        result.data.forEach((request) => {
          const row = createRequestRow(request);
          tableBody.appendChild(row);
        });
      }

      loading.style.display = "none";
      tableContainer.style.display = "block";
    } else {
      showAlert("Failed to load requests", "error");
    }
  } catch (error) {
    console.error("Error loading requests:", error);
    showAlert("Error connecting to server", "error");
    loading.style.display = "none";
  }
}

function createRequestRow(request) {
  const row = document.createElement("tr");

  const statusClass = `status-${request.status.toLowerCase()}`;
  const requestDate = new Date(request.request_date).toLocaleDateString();

  let actionButtons = "";
  if (request.status === "Pending") {
    actionButtons = `
            <button class="btn btn-success btn-small" onclick="approveRequest(${request.id})">Approve</button>
            <button class="btn btn-danger btn-small" onclick="rejectRequest(${request.id})">Reject</button>
        `;
  }

  row.innerHTML = `
        <td>${request.id}</td>
        <td>${request.employee_name}</td>
        <td>${requestDate}</td>
        <td>₹${request.total_amount.toFixed(2)}</td>
        <td><span class="status-badge ${statusClass}">${
    request.status
  }</span></td>
        <td>
            <div class="action-buttons">
                <button class="btn btn-secondary btn-small" onclick="viewRequest(${
                  request.id
                })">View</button>
                ${actionButtons}
            </div>
        </td>
    `;

  return row;
}

// ==================== VIEW REQUEST DETAILS ====================

async function viewRequest(requestId) {
  try {
    const response = await fetch(`${API_BASE_URL}/requests/${requestId}`);
    const result = await response.json();

    if (result.success) {
      currentRequest = result.data;
      displayRequestDetails(result.data);
      document.getElementById("requestModal").classList.add("active");
    } else {
      showAlert("Failed to load request details", "error");
    }
  } catch (error) {
    console.error("Error loading request:", error);
    showAlert("Error connecting to server", "error");
  }
}

function displayRequestDetails(request) {
  const modalBody = document.getElementById("modalBody");
  const requestDate = new Date(request.request_date).toLocaleDateString();
  const approvedDate = request.approved_date
    ? new Date(request.approved_date).toLocaleDateString()
    : "N/A";

  let itemsHtml = "";
  request.items.forEach((item) => {
    itemsHtml += `
            <div class="item-detail">
                <span>${item.item_name}</span>
                <span>${item.quantity} × ₹${item.rate.toFixed(
      2
    )} = ₹${item.total_price.toFixed(2)}</span>
            </div>
        `;
  });

  modalBody.innerHTML = `
        <div style="margin-bottom: 20px;">
            <p><strong>Request ID:</strong> ${request.id}</p>
            <p><strong>Employee Name:</strong> ${request.employee_name}</p>
            <p><strong>Request Date:</strong> ${requestDate}</p>
            <p><strong>Status:</strong> <span class="status-badge status-${request.status.toLowerCase()}">${
    request.status
  }</span></p>
            <p><strong>Total Amount:</strong> ₹${request.total_amount.toFixed(
              2
            )}</p>
            ${
              request.remarks
                ? `<p><strong>Remarks:</strong> ${request.remarks}</p>`
                : ""
            }
            ${
              request.approved_by
                ? `<p><strong>Approved/Rejected By:</strong> ${request.approved_by}</p>`
                : ""
            }
            ${
              request.approved_date
                ? `<p><strong>Action Date:</strong> ${approvedDate}</p>`
                : ""
            }
        </div>
        <h3 style="margin-bottom: 10px;">Items</h3>
        ${itemsHtml}
    `;
}

function closeModal() {
  document.getElementById("requestModal").classList.remove("active");
  currentRequest = null;
}

// Close modal when clicking outside
document
  .getElementById("requestModal")
  .addEventListener("click", function (event) {
    if (event.target === this) {
      closeModal();
    }
  });

// ==================== APPROVE REQUEST ====================

async function approveRequest(requestId) {
  const managerName = prompt("Enter your name (Manager):");
  if (!managerName || managerName.trim() === "") {
    showAlert("Manager name is required", "error");
    return;
  }

  // --- ALLOW ONLY ADMIN ---
  if (managerName.trim().toLowerCase() !== "admin") {
    showAlert("Only ADMIN can approve requests", "error");
    return;
  }

  const remarks = prompt("Approval remarks (optional):") || "";

  const requestBody = {
    manager_name: managerName.trim(),
    remarks: remarks.trim(),
  };

  try {
    const response = await fetch(
      `${API_BASE_URL}/requests/${requestId}/approve`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(requestBody),
      }
    );

    const result = await response.json();

    if (result.success) {
      showAlert("Request approved successfully!", "success");
      loadRequests();
    } else {
      showAlert(result.error || "Failed to approve request", "error");
    }
  } catch (error) {
    console.error("Error approving request:", error);
    showAlert("Error connecting to server", "error");
  }
}

// ==================== REJECT REQUEST ====================

async function rejectRequest(requestId) {
  const managerName = prompt("Enter your name (Manager):");
  if (!managerName || managerName.trim() === "") {
    showAlert("Manager name is required", "error");
    return;
  }

  // --- ALLOW ONLY ADMIN ---
  if (managerName.trim().toLowerCase() !== "admin") {
    showAlert("Only ADMIN can reject requests", "error");
    return;
  }

  const remarks = prompt("Rejection reason:") || "";

  const requestBody = {
    manager_name: managerName.trim(),
    remarks: remarks.trim(),
  };

  try {
    const response = await fetch(
      `${API_BASE_URL}/requests/${requestId}/reject`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(requestBody),
      }
    );

    const result = await response.json();

    if (result.success) {
      showAlert("Request rejected successfully!", "success");
      loadRequests();
    } else {
      showAlert(result.error || "Failed to reject request", "error");
    }
  } catch (error) {
    console.error("Error rejecting request:", error);
    showAlert("Error connecting to server", "error");
  }
}
