include $(TOPDIR)/rules.mk

PKG_NAME:=umi-sysupgrade
PKG_RELEASE:=5
PKG_LICENSE:=GPL-2.0-or-later

include $(INCLUDE_DIR)/package.mk

define Package/umi-sysupgrade
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Experimental UM3568M2 vendor-layout sysupgrade
  DEPENDS:=@TARGET_rockchip_armv8 +bash +tar +gzip +e2fsprogs +resize2fs +coreutils-stat +coreutils-od +coreutils-dd +debugfs +fdt-utils
endef

define Build/Compile
endef

define Package/umi-sysupgrade/install
	$(INSTALL_DIR) $(1)/usr/libexec
	$(INSTALL_BIN) ./files/umi-sysupgrade $(1)/usr/libexec/umi-sysupgrade
endef

$(eval $(call BuildPackage,umi-sysupgrade))
