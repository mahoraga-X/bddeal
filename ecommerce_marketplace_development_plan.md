# Multi-Vendor E-Commerce Marketplace --- Phase-by-Phase Development Plan

## Project Goal

Build a full-stack, mobile-friendly multi-vendor e-commerce marketplace
with: - Customer, seller, and administrator roles. - Product discovery,
cart, checkout, payments, and order tracking. - Buyer--seller
messaging. - Seller and admin dashboards. - One polished headlining
feature: an **AI Shopping Assistant**.

Build the project incrementally. Complete and test each phase before
moving to the next. Do not skip phases or implement unfinished features
just to make the interface look complete.

------------------------------------------------------------------------

## Instructions for the AI Development Agent

1.  First inspect the existing repository, project files, database, and
    installed dependencies.
2.  Do not overwrite or delete existing work without explaining why and
    receiving approval.
3.  Before coding, provide a short implementation plan for the current
    phase and identify files that will be created or changed.
4.  Follow the existing architecture and coding conventions where
    possible. If no stack exists, recommend a suitable stack and wait
    for approval before initializing it.
5.  Use environment variables for secrets and configuration. Never
    hardcode API keys, payment credentials, or database passwords.
6.  Implement real functionality. Do not use fake buttons, placeholder
    dashboards, or hardcoded data in production flows.
7.  Validate all input on both client and server. Enforce role-based
    authorization on the server, not only in the interface.
8.  Use secure password hashing, prepared database queries/ORM
    protections, safe session or token handling, and HTTPS in
    deployment.
9.  Keep the interface responsive, accessible, consistent, and easy to
    use.
10. Add database migrations or versioned schema changes. Do not make
    undocumented manual database changes.
11. Add useful loading, empty, success, and error states.
12. After each phase, run relevant tests, fix errors, and report:
    -   What was implemented.
    -   Files changed.
    -   Database changes.
    -   Tests performed and results.
    -   Known limitations.
    -   Exact steps to run and verify the phase.
13. Do not begin the next phase until the current phase meets its
    acceptance criteria.
14. Keep `README.md` updated and maintain a `PROMPTS_LOG.md` containing
    the prompts used during development, as required by the project
    brief.

------------------------------------------------------------------------

# Phase 0 --- Repository Inspection and Project Planning

### Tasks

-   Inspect the repository structure and identify the current framework,
    language, database, and dependencies.
-   Check whether authentication, database tables, pages, or components
    already exist.
-   Identify broken, incomplete, duplicated, or unused code.
-   Define the application architecture and folder structure.
-   Confirm the development and deployment approach.
-   Define the customer, seller, and admin permissions.
-   Create a feature list and implementation roadmap.

### Deliverables

-   Repository audit.
-   Architecture proposal.
-   Database design/ERD.
-   Role-permission matrix.
-   Phase-by-phase task checklist.

### Acceptance Criteria

-   Existing work is understood and preserved.
-   The proposed architecture supports multiple sellers.
-   Every major feature has a clear owner/module and data requirements.
-   No feature implementation begins before the plan is approved.

------------------------------------------------------------------------

# Phase 1 --- Project Foundation and Database

### Tasks

-   Configure the application and development environment.
-   Configure database connection through environment variables.
-   Establish a consistent folder and component structure.
-   Create database migrations/schema for:
    -   Users
    -   Customer profiles
    -   Seller profiles
    -   Addresses
    -   Categories
    -   Products
    -   Product images
    -   Product variants, if needed
    -   Inventory
    -   Carts and cart items
    -   Orders and order items
    -   Payments
    -   Shipments
    -   Reviews
    -   Wishlists
    -   Coupons
    -   Conversations and messages
    -   Notifications
    -   Seller commissions
    -   Refund requests
-   Add appropriate primary keys, foreign keys, indexes, constraints,
    and timestamps.
-   Seed a small set of development data without using real customer
    information.

### Acceptance Criteria

-   Application starts successfully.
-   Database connection works.
-   Migrations run on a clean database.
-   Relationships and constraints are valid.
-   Secrets are not committed to the repository.

------------------------------------------------------------------------

# Phase 2 --- UI Foundation and Shared Layout

### Tasks

-   Establish design tokens: colors, typography, spacing, borders,
    shadows, and breakpoints.
-   Build reusable components:
    -   Header/navigation
    -   Footer
    -   Buttons and form controls
    -   Product cards
    -   Search bar
    -   Filter controls
    -   Modal/dialog
    -   Toast/alert
    -   Pagination
    -   Loading skeletons
    -   Empty and error states
-   Build responsive layouts for desktop, tablet, and mobile.
-   Create initial pages for home, product listing, product details,
    login, and registration.
-   Ensure consistent navigation and visual hierarchy.

### Acceptance Criteria

-   Shared components are reused instead of duplicated.
-   Layout works on common mobile and desktop widths.
-   Navigation links lead to real routes.
-   Forms and controls are keyboard accessible.
-   No major layout overflow or broken responsive states.

------------------------------------------------------------------------

# Phase 3 --- Authentication and Role-Based Access

### Tasks

-   Implement customer registration and login.
-   Implement seller registration and login.
-   Implement admin account access securely.
-   Add logout and session/token expiration handling.
-   Add password hashing and password validation.
-   Add profile viewing and editing.
-   Add password reset flow if supported by the chosen environment.
-   Protect routes and backend endpoints by role.
-   Add seller verification status: pending, approved, rejected, or
    suspended.
-   Prevent unapproved sellers from publishing products or receiving
    orders.

### Acceptance Criteria

-   Customers, sellers, and admins can authenticate.
-   Users cannot access another role's protected pages or API endpoints.
-   Passwords are never stored in plaintext.
-   Invalid credentials and unauthorized access are handled safely.
-   Seller approval rules are enforced server-side.

------------------------------------------------------------------------

# Phase 4 --- Product Catalog and Seller Product Management

### Tasks

-   Build product listing and product details pages.
-   Implement categories and subcategories.
-   Implement search by product name and relevant attributes.
-   Implement filters for category, price, rating, availability, and
    seller.
-   Implement sorting by price, rating, newest, and popularity.
-   Allow approved sellers to:
    -   Create products.
    -   Upload and manage product images.
    -   Edit product details.
    -   Set price and stock.
    -   Manage product variants where applicable.
    -   Publish, unpublish, or archive products.
-   Validate product data and image uploads.
-   Ensure each seller can manage only their own products.
-   Display seller identity and product availability.

### Acceptance Criteria

-   Customers can browse, search, filter, sort, and view products.
-   Approved sellers can manage their own listings.
-   Sellers cannot edit another seller's products.
-   Stock and price are stored consistently.
-   Invalid or unsafe uploads are rejected.

------------------------------------------------------------------------

# Phase 5 --- Cart, Wishlist, and Product Comparison

### Tasks

-   Add products to cart.
-   Update quantities and remove cart items.
-   Show subtotal, discounts, and estimated total.
-   Persist cart data for authenticated users.
-   Handle unavailable products and stock changes.
-   Add wishlist functionality.
-   Add product comparison for selected products using relevant
    attributes.
-   Merge guest cart with customer cart after login if guest carts are
    supported.

### Acceptance Criteria

-   Cart totals are calculated on the server and cannot be manipulated
    by changing client values.
-   Quantity cannot exceed available stock.
-   Wishlist changes persist.
-   Product comparison displays accurate product attributes.
-   Cart handles deleted, unavailable, or price-changed products
    gracefully.

------------------------------------------------------------------------

# Phase 6 --- Checkout, Payment, and Order Creation

### Tasks

-   Build checkout flow.
-   Collect and validate shipping address and contact details.
-   Show order summary, shipping cost, discounts, and final total.
-   Implement coupon validation and application.
-   Integrate a payment provider suitable for the target market.
-   Support payment success, failure, cancellation, and pending states.
-   Verify payment status through trusted server-side provider
    confirmation/webhooks.
-   Create orders and order items safely.
-   Prevent duplicate orders and duplicate payment processing.
-   Record order status and payment status separately.
-   Reduce or reserve stock safely to prevent overselling.

### Acceptance Criteria

-   Checkout totals are calculated and verified server-side.
-   Orders are created only through valid checkout flows.
-   Payment status is verified server-side.
-   Failed or cancelled payments do not appear as successful.
-   Stock cannot become negative due to concurrent purchases.
-   Payment secrets and sensitive data are never exposed to the client.

------------------------------------------------------------------------

# Phase 7 --- Order Management and Delivery Tracking

### Tasks

-   Build customer order history and order details.
-   Build seller order management for the seller's own products/orders.
-   Implement order status flow, such as:
    -   Pending
    -   Confirmed
    -   Processing
    -   Shipped
    -   Delivered
    -   Cancelled
-   Record status history with timestamps and responsible actor.
-   Add shipment and tracking information.
-   Allow eligible customers to request cancellation.
-   Notify relevant users when order status changes.
-   Build an admin view for monitoring and resolving order issues.

### Acceptance Criteria

-   Customers see only their own orders.
-   Sellers see only orders relevant to their products.
-   Status transitions follow defined business rules.
-   Status history is retained.
-   Tracking information is displayed accurately.
-   Cancellation rules are enforced.

------------------------------------------------------------------------

# Phase 8 --- Reviews, Ratings, Coupons, and Notifications

### Tasks

-   Allow eligible customers to review purchased products.
-   Add rating summaries and review sorting.
-   Prevent duplicate or fraudulent review submissions where possible.
-   Implement coupon creation, eligibility, expiry, usage limits, and
    discount calculation.
-   Add in-app notifications for:
    -   Order updates
    -   Seller approval/rejection
    -   New messages
    -   Price drops on wishlisted products
    -   Low stock alerts for sellers
    -   Refund updates
-   Add notification read/unread states.
-   Add notification preferences if practical.

### Acceptance Criteria

-   Only eligible customers can submit purchase-verified reviews.
-   Coupon rules are enforced server-side.
-   Notifications are linked to the correct user.
-   Users can mark notifications as read.
-   Notification links lead to the relevant page.

------------------------------------------------------------------------

# Phase 9 --- Buyer--Seller Messaging

### Tasks

-   Allow customers to start a conversation with a seller from a product
    page or order page.
-   Build conversation list and message history.
-   Implement real-time messaging using a suitable technology supported
    by the chosen stack.
-   If real-time infrastructure is unavailable, implement reliable
    polling and document the limitation.
-   Add unread message indicators.
-   Add timestamps and message delivery states where supported.
-   Prevent users from accessing conversations they are not part of.
-   Add customer-support/admin access only through explicit support
    workflows.

### Acceptance Criteria

-   Buyers can message the relevant seller.
-   Messages are persisted and shown in the correct conversation.
-   Users cannot read or send messages in unrelated conversations.
-   New messages update the UI without requiring a full page reload.
-   Empty, loading, and failure states are handled.

------------------------------------------------------------------------

# Phase 10 --- Seller Dashboard and Analytics

### Tasks

-   Build seller dashboard with:
    -   Total sales
    -   Revenue
    -   Order count
    -   Pending orders
    -   Product count
    -   Low-stock products
-   Add daily, weekly, and monthly sales views.
-   Show best-selling products.
-   Show sales trends and order status breakdown.
-   Add inventory alerts.
-   Add product and order management shortcuts.
-   Ensure analytics are scoped to the authenticated seller.

### Acceptance Criteria

-   Dashboard values come from database records, not hardcoded values.
-   Seller data is isolated.
-   Revenue calculations account for refunds, discounts, and commissions
    as defined by the business rules.
-   Empty states display correctly when a seller has no sales.

------------------------------------------------------------------------

# Phase 11 --- Admin Dashboard and Marketplace Governance

### Tasks

-   Build admin dashboard with platform-wide metrics:
    -   Total users
    -   Active sellers
    -   Pending seller applications
    -   Total orders
    -   Gross sales
    -   Platform commission
    -   Refund requests
-   Implement seller approval, rejection, suspension, and reactivation.
-   Implement user management.
-   Implement product moderation.
-   Implement order and dispute monitoring.
-   Implement refund request review and status updates.
-   Configure platform commission rules.
-   Maintain audit logs for important administrative actions.

### Acceptance Criteria

-   Only admins can access admin functions.
-   Admin actions are recorded.
-   Admins can review and manage sellers, products, orders, and
    disputes.
-   Platform-wide metrics are calculated from actual records.

------------------------------------------------------------------------

# Phase 12 --- Headlining Feature: AI Shopping Assistant

## Objective

Create an AI-powered assistant that helps customers discover,
understand, and compare products using natural-language requests.

### Example Requests

-   "Find me a gaming laptop under ৳80,000."
-   "Which phone has the best camera?"
-   "Compare these two products."
-   "Suggest a gift for someone who likes photography."
-   "Find a black formal shoe under ৳3,000."

### Tasks

-   Design a chat-style assistant interface.
-   Connect the assistant to an LLM through a secure backend
    integration.
-   Keep API keys on the server.
-   Convert user requests into structured search criteria where
    possible.
-   Retrieve matching products from the actual marketplace database.
-   Return product cards with price, seller, rating, availability, and
    product links.
-   Support product comparisons using actual database attributes.
-   Ask a concise follow-up question when essential criteria are
    missing.
-   Clearly state when no matching products are found.
-   Restrict the assistant to marketplace-related tasks.
-   Do not allow the model to invent products, prices, stock, ratings,
    discounts, or seller information.
-   Add safeguards against prompt injection and unauthorized data
    access.
-   Add request limits and safe error handling.
-   Provide a fallback when the AI provider is unavailable.

### Acceptance Criteria

-   Assistant recommendations are based on real marketplace data.
-   Product links open the correct product pages.
-   Prices and availability match the database at response time.
-   The assistant does not invent product information.
-   API keys and private data are protected.
-   The marketplace remains usable if the AI service is unavailable.

------------------------------------------------------------------------

# Phase 13 --- Additional Customer Experience Features

Implement these after all core marketplace flows work.

### Features

-   Personalized product recommendations based on browsing and purchase
    history.
-   Recently viewed products.
-   Price-drop alerts for wishlist items.
-   Flash sales with start and end times.
-   Abandoned-cart reminders.
-   Smart deal finder.
-   Voice search, if supported by the chosen browser/device environment.
-   Delivery map integration, if a suitable tracking provider is
    available.

### Acceptance Criteria

-   Features use real user and product data.
-   Users can control or disable optional notifications.
-   Recommendations do not expose another user's private activity.
-   Time-limited offers are validated on the server.
-   Unsupported integrations are documented rather than simulated.

------------------------------------------------------------------------

# Phase 14 --- Security, Performance, and Reliability

### Security Tasks

-   Review authentication and authorization across every endpoint.
-   Verify password hashing and secure session/token handling.
-   Use prepared queries or safe ORM operations.
-   Protect against SQL injection, XSS, CSRF, and insecure direct object
    references.
-   Validate and sanitize all inputs.
-   Validate uploaded file types, sizes, and storage paths.
-   Rate-limit login, messaging, and sensitive endpoints.
-   Protect payment workflows and verify provider callbacks.
-   Avoid exposing stack traces, secrets, and sensitive user data.
-   Use HTTPS in production.

### Performance Tasks

-   Optimize database queries and add appropriate indexes.
-   Add pagination to product, order, and message lists.
-   Optimize images and use suitable image sizes.
-   Avoid unnecessary API requests and repeated database queries.
-   Add caching where appropriate.
-   Test with multiple concurrent users.
-   Target page loads under two seconds under a defined and realistic
    test environment.

### Reliability Tasks

-   Add centralized error handling and useful logs.
-   Handle external service failures.
-   Configure regular database backups.
-   Test backup restoration.
-   Add health checks where appropriate.

### Acceptance Criteria

-   No known critical authorization or data exposure issues remain.
-   Common pages and queries perform acceptably under the test
    conditions.
-   Errors are handled without exposing sensitive information.
-   Backups can be restored successfully.
-   Performance claims include the test environment and measurements.

------------------------------------------------------------------------

# Phase 15 --- Testing and Bug Fixing

### Tasks

-   Write and run unit tests for business logic.
-   Write integration tests for APIs and database operations.
-   Test role permissions.
-   Test customer, seller, and admin workflows.
-   Test cart calculations, coupons, stock handling, and checkout.
-   Test payment success and failure using the provider's test
    environment.
-   Test order status transitions and cancellations.
-   Test messaging and notifications.
-   Test AI assistant responses against real product records.
-   Test responsive layouts on mobile, tablet, and desktop.
-   Test invalid inputs, empty states, network failures, and concurrent
    actions.
-   Fix bugs and remove unused code.

### Essential End-to-End Scenarios

1.  Customer registers, logs in, browses products, and adds an item to
    the cart.
2.  Customer checks out and completes a test payment.
3.  Customer views the order and tracks its status.
4.  Customer messages the seller.
5.  Seller registers and waits for admin approval.
6.  Admin approves the seller.
7.  Seller creates a product and manages stock.
8.  Seller processes an order.
9.  Customer submits a review after an eligible purchase.
10. Customer uses the AI assistant to find and compare real products.
11. Admin reviews a dispute or refund request.

### Acceptance Criteria

-   All essential end-to-end scenarios pass.
-   Critical bugs are fixed.
-   Role and data-isolation tests pass.
-   No core workflow relies on hardcoded demo data.

------------------------------------------------------------------------

# Phase 16 --- Finalization and Submission

### Tasks

-   Clean up the codebase and remove unused files and debug code.
-   Add `.env.example` without real secrets.
-   Write a complete `README.md` containing:
    -   Project overview
    -   Features
    -   Technology stack
    -   Architecture overview
    -   Database setup
    -   Environment configuration
    -   Installation and run instructions
    -   Test instructions
    -   Demo account setup, if applicable
    -   AI assistant setup
    -   Payment provider test setup
    -   Known limitations
-   Maintain `PROMPTS_LOG.md` with prompts used during development.
-   Add screenshots to the README if useful.
-   Verify that a new developer can set up the project by following the
    README.
-   Prepare a final demonstration flow.

### Acceptance Criteria

-   Repository contains complete source code.
-   README setup instructions work from a clean environment.
-   Prompt log is included.
-   No credentials or private data are committed.
-   Core features are demonstrable.

------------------------------------------------------------------------

## Recommended Build Priority

### Must Complete

-   Phase 0--7: Foundation and core shopping workflow.
-   Phase 9: Buyer--seller messaging.
-   Phase 10--11: Seller and admin dashboards.
-   Phase 12: AI Shopping Assistant.
-   Phase 14--16: Security, testing, and submission.

### Add After Core Features

-   Phase 8: Reviews, coupons, and notifications.
-   Phase 13: Additional customer experience features.

Do not sacrifice checkout correctness, access control, or data integrity
to add more features.

------------------------------------------------------------------------

## Global Definition of Done

A phase is complete only when: - Its functionality works end to end. -
Its acceptance criteria pass. - Relevant tests pass. - No critical
errors remain. - Existing features still work. - Database changes are
documented. - README and prompt log are updated where necessary. - The
agent provides a concise completion report.

**Development rule:** Work on one phase at a time. Do not move forward
until the current phase is implemented, tested, and approved.
