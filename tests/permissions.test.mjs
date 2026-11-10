/**
 * Gating de la UI por permisos de Clerk: qué acciones ve cada rol y qué mensaje
 * se muestra ante un 403 del backend. Lógica pura, sin React ni Clerk.
 */
import assert from "node:assert/strict";
import test from "node:test";

import {
  NO_CAPABILITIES,
  PERMISSIONS,
  canAssignLocalRole,
  canOpenProduct,
  capabilitiesFrom,
  forbiddenMessage,
  mergedHas,
  effectivePermissions,
  ROLE_EXTRAS,
  productFormAccess,
  roleLabel,
} from "../src/utils/permissions.ts";

const roles = {
  admin: Object.values(PERMISSIONS),
  encargado: Object.values(PERMISSIONS),
  member: [
    PERMISSIONS.salesCreate, PERMISSIONS.salesRead,
    PERMISSIONS.productsRead,
    PERMISSIONS.labelsPrint,
    PERMISSIONS.missingManage,
  ],
};
const capabilitiesOf = (role) =>
  capabilitiesFrom((permission) => roles[role].includes(permission));

test("los permisos coinciden con los creados en Clerk y en el backend", () => {
  assert.deepEqual(Object.values(PERMISSIONS).sort(), [
    "org:closures:manage",
    "org:export:register",
    "org:labels:print",
    "org:missing:manage",
    "org:orders:deliver",
    "org:orders:read",
    "org:prices:edit",
    "org:products:manage",
    "org:products:read",
    "org:sales:create",
    "org:sales:read",
  ]);
});

test("el empleado lee, imprime y anota faltantes, pero no cambia precios ni borra", () => {
  assert.deepEqual(capabilitiesOf("member"), {
    canCreateSales: true, canReadSales: true, canManageClosures: false,
    canReadOrders: false, canDeliverOrders: false,
    canReadProducts: true,
    canManageProducts: false,
    canEditPrices: false,
    canPrintLabels: true,
    canManageMissing: true,
    canExportRegister: false,
  });
});

test("el admin tiene todas las capacidades", () => {
  assert.ok(Object.values(capabilitiesOf("admin")).every(Boolean));
});

test("sin sesión cargada no se habilita nada", () => {
  assert.ok(Object.values(NO_CAPABILITIES).every((value) => value === false));
  assert.equal(canOpenProduct(NO_CAPABILITIES), false);
});

test("el empleado abre un producto sólo para ver y crear oferta", () => {
  const access = productFormAccess(capabilitiesOf("member"), false);
  assert.deepEqual(access, {
    canEditDetails: false,
    canEditPrice: false,
    canSubmit: false,
    canCreateOffer: true,
  });
  assert.equal(canOpenProduct(capabilitiesOf("member")), true);
});

test("el empleado no puede dar de alta productos", () => {
  assert.equal(productFormAccess(capabilitiesOf("member"), true).canSubmit, false);
});

test("con sólo prices:edit se edita el precio pero no los datos", () => {
  const onlyPrices = capabilitiesFrom((p) => p === PERMISSIONS.pricesEdit);
  assert.deepEqual(productFormAccess(onlyPrices, false), {
    canEditDetails: false,
    canEditPrice: true,
    canSubmit: true,
    canCreateOffer: false,
  });
});

test("en el alta el precio inicial depende de gestionar productos, no de prices:edit", () => {
  const catalogOnly = capabilitiesFrom((p) => p === PERMISSIONS.productsManage);
  const access = productFormAccess(catalogOnly, true);
  assert.equal(access.canEditPrice, true);
  assert.equal(access.canSubmit, true);
  assert.equal(productFormAccess(catalogOnly, false).canEditPrice, false);
});

test("el 403 del backend se traduce según su código", () => {
  const denied = { detail: { code: "permission_denied", message: "x" } };
  assert.match(forbiddenMessage(denied), /no permite esta acción/);
  assert.match(
    forbiddenMessage({ detail: { code: "organization_required" } }),
    /organización/,
  );
  assert.match(
    forbiddenMessage({ detail: { code: "unsupported_token" } }),
    /volvé a ingresar/,
  );
  assert.match(forbiddenMessage(null), /no permite esta acción/);
});

test("el encargado local suma permisos a los del token de Clerk", () => {
  const memberToken = (permission) => roles.member.includes(permission);
  const serverPermissions = [
    ...roles.member,
    PERMISSIONS.productsManage,
    PERMISSIONS.pricesEdit,
    PERMISSIONS.exportRegister,
    PERMISSIONS.closuresManage,
    PERMISSIONS.ordersRead,
    PERMISSIONS.ordersDeliver,
  ];
  const encargado = capabilitiesFrom(mergedHas(memberToken, serverPermissions));
  assert.ok(Object.values(encargado).every(Boolean));
  // Mientras el backend no respondió, sólo valen los del token.
  assert.deepEqual(capabilitiesFrom(mergedHas(memberToken, null)), capabilitiesOf("member"));
});

test("el rol local sólo se asigna a empleados que no son uno mismo", () => {
  assert.equal(canAssignLocalRole({ clerk_role: "org:member", is_self: false }), true);
  assert.equal(canAssignLocalRole({ clerk_role: "org:member", is_self: true }), false);
  assert.equal(canAssignLocalRole({ clerk_role: "org:admin", is_self: false }), false);
});

test("los roles se muestran con nombre en castellano", () => {
  assert.equal(roleLabel("org:encargado"), "Encargado");
  assert.equal(roleLabel("org:member"), "Empleado");
  assert.equal(roleLabel("org:admin"), "Administrador");
  assert.equal(roleLabel("org:otro"), "org:otro");
});

test("admin tiene todas las capacidades sin respuesta del servidor ni permisos Clerk", () => {
  for (const server of [null, []]) {
    assert.ok(Object.values(capabilitiesFrom(effectivePermissions("org:admin", () => false, server))).every(Boolean));
  }
});
test("empleado vende y encargado agrega historial y cierre", () => {
  const member = capabilitiesFrom(effectivePermissions("org:member", () => false, null));
  assert.equal(member.canCreateSales, true);
  assert.equal(member.canReadSales, false);
  assert.equal(member.canManageClosures, false);
  const boss = capabilitiesFrom(effectivePermissions("org:encargado", () => false, []));
  assert.equal(boss.canCreateSales, true);
  assert.equal(boss.canReadSales, true);
  assert.equal(boss.canManageClosures, true);
  assert.equal(effectivePermissions("org:encargado", () => false, [])("org:sys_memberships:manage"), false);
});
test("sin rol no se conservan capacidades de una sesión anterior", () => {
  assert.deepEqual(capabilitiesFrom(effectivePermissions(null, () => true, Object.values(PERMISSIONS))), NO_CAPABILITIES);
  assert.equal(effectivePermissions("org:viewer", () => false, null)(PERMISSIONS.salesCreate), false);
});
test("permisos explícitos y extras por rol se unen sin perder permisos existentes", () => {
  const has = effectivePermissions("org:member", (p) => p === PERMISSIONS.productsRead, [PERMISSIONS.labelsPrint]);
  for (const key of [PERMISSIONS.productsRead, PERMISSIONS.labelsPrint, PERMISSIONS.salesCreate]) assert.equal(has(key), true);
  assert.deepEqual(ROLE_EXTRAS["org:member"], [PERMISSIONS.salesCreate, PERMISSIONS.ordersRead, PERMISSIONS.ordersDeliver]);
});
