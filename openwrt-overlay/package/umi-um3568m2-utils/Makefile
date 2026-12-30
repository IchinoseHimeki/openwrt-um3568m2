# SPDX-License-Identifier: GPL-2.0-or-later

include $(TOPDIR)/rules.mk

PKG_NAME:=umi-um3568m2-utils
PKG_RELEASE:=2
PKGARCH:=all
PKG_LICENSE:=GPL-2.0-or-later

include $(INCLUDE_DIR)/package.mk

define Package/umi-um3568m2-utils
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=UMI UM3568M2 eMMC expansion helper
  DEPENDS:=@TARGET_rockchip_armv8 +sfdisk +resize2fs +coreutils-od
endef

define Package/umi-um3568m2-utils/description
  Explicit two-stage helper for extending the vendor-layout p2 partition and
  resizing its ext4 root filesystem. Nothing runs unless apply is requested.
endef

define Build/Compile
endef

define Package/umi-um3568m2-utils/install
	$(INSTALL_DIR) $(1)/usr/sbin
	$(INSTALL_BIN) ./files/usr/sbin/umi-expand-emmc $(1)/usr/sbin/umi-expand-emmc
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/etc/init.d/umi-expand-emmc $(1)/etc/init.d/umi-expand-emmc
endef

$(eval $(call BuildPackage,umi-um3568m2-utils))
